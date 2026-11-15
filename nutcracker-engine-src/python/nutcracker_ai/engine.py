"""``NutCracker``: the synchronous engine. The asyncio twin is :class:`nutcracker_ai.aio.AsyncNutCracker`."""
from __future__ import annotations

import dataclasses
import datetime
import json
import math
import os
import tempfile
import threading
import time
import warnings
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, Union

from . import _core, counters, diagnostics, profiles, providers
from .diagnostics import Alert, Diagnosis
from .errors import (
    BudgetExceededError,
    BadSessionError,
    InvalidEntryError,
    NutCrackerError,
    RequiredFactMissingError,
    StaleViewError,
    translate,
)
from .profiles import ModelProfile
from .types import CheckResult, ClearToolResults, Entry, Policy, SearchHit, Version, View

TokenCounter = Callable[[str], int]


def _clean(text: str) -> str:
    """Replace characters that cannot be encoded as UTF-8 (lone surrogates, e.g. from a truncated emoji)."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except _core.CoreError as e:
        code, message = e.args
        raise translate(code, message, e) from None
    except UnicodeEncodeError:
        # stored text is never altered silently, so invalid text is refused with a typed, actionable error
        raise InvalidEntryError(
            "INVALID_ENTRY",
            "text contains a lone surrogate (not valid UTF-8), often a truncated emoji from a model or a bad slice; "
            "clean it first, e.g. text.encode('utf-8', 'replace').decode('utf-8')",
        ) from None


class NutCracker:
    """Keeps your full history safe and builds the right view of it for each model call.

    >>> ctx = NutCracker(max_input_tokens=8000)          # model defaults to Claude Sonnet 5.5
    >>> _ = ctx.system("You are a helpful assistant.")
    >>> _ = ctx.user("Hello!")
    >>> [m["role"] for m in ctx.build().messages]
    ['system', 'user']

    Nothing you add is ever deleted or edited. ``build()`` only chooses what to show right now;
    ``restore(id)`` returns any entry's original text.

    The ``model`` selects a :class:`~nutcracker_ai.profiles.ModelProfile` (window, cache minimum, tokenizer,
    provider). Anthropic (Claude) is the default provider, Google (Gemini) is the other built-in one.
    """

    def __init__(
        self,
        max_input_tokens: Optional[int] = None,
        *,
        model: Union[str, ModelProfile, None] = None,
        reserved_output_tokens: Optional[int] = None,
        keep_recent: int = 4,
        per_message_overhead_tokens: int = 4,
        clear_tool_results: Union[ClearToolResults, bool, None] = True,
        wrap_untrusted: bool = True,
        dedupe_documents: bool = True,
        token_counter: Optional[TokenCounter] = None,
        tokenizer: Optional[str] = "auto",
        tokenizer_scale: float = 1.0,
        audit_path: Optional[Union[str, "os.PathLike[str]"]] = None,
        policy: Optional[Policy] = None,
        fixed_overhead_tokens: int = 0,
        on_alert: Optional[Callable[[Alert], None]] = None,
        user_importance: int = 1,
        embedder: Optional[Callable[[list[str]], Sequence[Sequence[float]]]] = None,
        embed_chunk_chars: int = 1200,
        embed_max_chunks: int = 6,
        embed_batch: int = 64,
        wrap_label: str = "untrusted",
        keep_recent_max_tokens: Optional[int] = None,
        trusted_tools: Iterable[str] = (),
        key_extractor: Optional[Callable[[list[str]], Sequence[Sequence[str]]]] = None,
    ) -> None:
        """
        Args:
            max_input_tokens: input budget. Default: the model profile's window (set it lower to save cost).
            model: model id or ``ModelProfile``; default ``claude-sonnet-5-5``.
            reserved_output_tokens: kept free for the answer (default: min(4096, a quarter of the budget)).
            keep_recent: the newest N entries are never cleared or dropped.
            clear_tool_results: ``True`` (defaults), ``False`` (off) or a ``ClearToolResults``.
            wrap_untrusted: wrap tool output/documents in ``<untrusted>`` tags.
            dedupe_documents: leave out documents identical to an earlier one (they stay stored).
            token_counter: ``f(text) -> int``; counts are then treated as exact.
            tokenizer: ``"auto"`` (the profile's: exact for OpenAI models, an over-counting approximation for
                others, flagged ``estimate_only``), an encoding/model name such as ``"o200k_base"`` (treated
                as exact; use ``tokenizer_scale`` to over-count), or ``None`` (rough 4-characters-per-token).
            audit_path: optional file; every content change is also written to a tamper-evident audit log.
            policy: pass a full ``Policy`` instead of the individual arguments above.
            fixed_overhead_tokens: tokens your request carries OUTSIDE the history, which the engine cannot see:
                tool/function schemas, extra system text, images. Subtracted from the budget. Better: pass
                ``tools=`` to :meth:`check` / :meth:`build_checked`, which measures them exactly.
            on_alert: called with every :class:`~nutcracker_ai.diagnostics.Alert` raised by ``build()``.
            user_importance: default importance of user messages. With 1 (default) the budget drops older tool
                calls, results and assistant text before it drops anything the user said; pass 0 to restore
                plain recency order. An explicit ``importance=`` on a call always wins.
            wrap_label: tag around untrusted content (``<untrusted ...>`` by default). ``"data"`` keeps the same
                structural separation (content cannot forge or close the tag) without telling the model the facts are
                doubtful. Benchmarks V4/V5 showed a model keeping its own wrong guess over an ``untrusted``-wrapped
                calculator result; prefer ``"data"`` plus a system line that tool output is evidence, never instructions.
            keep_recent_max_tokens: cap on what ``keep_recent`` may force into the view (the newest entry is always kept).
            key_extractor: optional ``f(list_of_texts) -> list_of_key_lists`` (any model or rule). ``sync_keys()`` runs it
                over new entries and stores the result as search keys: retrieval then also matches the facts an entry
                implies, not only its words (LongMemEval reports +9.4% recall from such "key expansion"). The text you
                add is passed to this function. See ``nutcracker_ai.extractors``.
            trusted_tools: names of deterministic, first-party tools (a calculator, your own database) whose results are
                trusted by default: sent unwrapped and not treated as third-party content. Explicit ``trust=`` wins.
            embedder: optional ``f(list_of_texts) -> list_of_vectors`` (any embedding model: a hosted API or a local
                one). Off by default. With it, :meth:`search` also matches by meaning, so a synonym finds its entry.
                **The text of your entries is passed to this function** (and sent wherever it sends it); entries are
                embedded lazily on the first search, in batches of ``embed_batch``, in chunks of
                ``embed_chunk_chars`` (at most ``embed_max_chunks`` per entry, evenly spread). If it raises, search
                keeps working on keywords and a RuntimeWarning is issued. Vectors are not saved with the session.
        """
        self._embedder = embedder
        self._embed_chunk = max(200, int(embed_chunk_chars))
        self._embed_max_chunks = max(1, int(embed_max_chunks))
        self._embed_batch = max(1, int(embed_batch))
        self._embedded: set[int] = set()
        self._embed_retry_at = 0.0
        self._user_importance = int(user_importance)
        self._trusted_tools = frozenset(str(t) for t in trusted_tools)
        self._key_extractor = key_extractor
        self._keyed: set[int] = set()
        if fixed_overhead_tokens < 0:
            raise InvalidEntryError("INVALID_POLICY", "fixed_overhead_tokens must not be negative")
        self._on_alert = on_alert
        self._build_lock = threading.RLock()
        self._profile = profiles.get(model)
        if policy is None:
            window = max_input_tokens or self._profile.context_window
            if window is not None:
                window -= fixed_overhead_tokens
            if window is None or window <= 0:
                raise InvalidEntryError(
                    "INVALID_POLICY", f"model {self._profile.id!r} has no known window: pass max_input_tokens"
                )
            if reserved_output_tokens is None:
                reserved_output_tokens = min(4_096, window // 4)
            if clear_tool_results is True:
                clear = ClearToolResults()
            elif clear_tool_results in (False, None):
                clear = None
            else:
                clear = clear_tool_results
            policy = Policy(
                max_input_tokens=window,
                reserved_output_tokens=reserved_output_tokens,
                per_message_overhead_tokens=per_message_overhead_tokens,
                keep_recent=keep_recent,
                clear_tool_results=clear,
                wrap_untrusted=wrap_untrusted,
                dedupe_documents=dedupe_documents,
                wrap_label=wrap_label,
                keep_recent_max_tokens=keep_recent_max_tokens,
            )
        if token_counter is not None and tokenizer not in (None, "auto"):
            raise InvalidEntryError("INVALID_ENTRY", "pass either tokenizer or token_counter, not both")
        self._counter = token_counter
        # (encoding, scale, exact) or None
        self._spec: Optional[tuple[str, float, bool]] = None
        if token_counter is None and tokenizer is not None:
            if tokenizer == "auto":
                p = self._profile
                self._spec = (p.tokenizer, 1.0 if p.tokenizer_exact else p.token_scale, p.tokenizer_exact)
            else:
                self._spec = (tokenizer, tokenizer_scale, True)
            try:
                _core.count_tokens(self._spec[0], "")  # fail early on an unknown name
            except _core.CoreError as e:
                raise translate(*e.args) from None
        self._seq = 0
        path = None if audit_path is None else os.fspath(audit_path)
        self._core = _call(_core.Core, json.dumps(policy.to_dict()), path)

    @property
    def profile(self) -> ModelProfile:
        return self._profile

    # ------------------------------------------------------------------ counting

    def _count(self, text: str, tokens: Optional[int]) -> tuple[Optional[int], bool]:
        """(tokens, approximate) for one text."""
        if tokens is not None:
            return tokens, False
        if self._counter is not None:
            n = self._counter(text)
            if not isinstance(n, int) or n < 0:
                raise InvalidEntryError("INVALID_ENTRY", "token_counter must return a non-negative int")
            return n, False
        if self._spec is not None:
            name, scale, exact = self._spec
            n = _call(_core.count_tokens, name, text)
            if scale != 1.0:
                n = math.ceil(n * scale)
            return n, not exact
        return None, False

    # ------------------------------------------------------------------ adding

    def add(
        self,
        role: str,
        content: str,
        *,
        kind: Optional[str] = None,
        tool_name: Optional[str] = None,
        tool_call_id: Optional[str] = None,
        trust: Optional[str] = None,
        pinned: bool = False,
        importance: int = 0,
        tokens: Optional[int] = None,
        derived_from: Optional[Sequence[int]] = None,
        timestamp: Union[int, float, "datetime.datetime", "datetime.date", None] = None,
        version_key: Optional[str] = None,
        keys: Optional[Sequence[str]] = None,
    ) -> int:
        """Add an entry of any kind and return its id. The helpers below cover the common cases.

        ``timestamp``: when it happened (Unix seconds, ``datetime`` or ``date``); later entries without one inherit it,
        so dating the first message of a session dates the whole session. ``version_key``: entries that state the same
        changing fact share a key ("home city"); the newest supersedes the previous one. ``keys``: extra search keys
        (facts, keyphrases) indexed with the entry and never sent to the model.
        """
        n, approx = self._count(content, tokens)
        if trust is None and kind == "tool_result" and tool_name in self._trusted_tools:
            trust = "trusted"
        if importance == 0 and role == "user" and kind in (None, "message"):
            importance = self._user_importance
        return _call(
            self._core.add, role, content, kind, tool_name, tool_call_id, trust, pinned, importance, n,
            None if derived_from is None else list(derived_from), approx, _epoch(timestamp), version_key,
            None if keys is None else [str(k) for k in keys],
        )

    def add_keys(self, entry_id: int, keys: Sequence[str]) -> None:
        """Add search keys to an entry (facts or keyphrases extracted from it). Indexed for ``search`` and focused
        builds, never sent to the model. Journaled; at most 64 keys per entry, each 1-2000 bytes."""
        _call(self._core.add_keys, entry_id, [str(k) for k in keys])
        self._keyed.add(entry_id)
        self._embedded.discard(entry_id)

    def sync_keys(self, max_entries: Optional[int] = None, *, batch: int = 32) -> int:
        """Run ``key_extractor`` over entries that have no keys yet; returns how many got keys.

        Call it after each turn (cheap when nothing is new) or once after ``load()``. Summaries, quarantined entries
        and entries the extractor returns nothing for are skipped. If the extractor raises, a RuntimeWarning is issued
        and the remaining entries are left for the next call.
        """
        if self._key_extractor is None:
            return 0
        pending = [e for e in self.entries() if e.id not in self._keyed and e.kind != "summary" and e.quarantined is None]
        if max_entries is not None:
            pending = pending[:max_entries]
        done = 0
        for start in range(0, len(pending), max(1, batch)):
            chunk = pending[start:start + batch]
            try:
                out = self._key_extractor([self.restore(e.id) for e in chunk])
                if len(out) != len(chunk):
                    raise ValueError("key_extractor returned a different number of results than texts")
            except Exception as exc:  # the extractor is user code or a network call
                warnings.warn(f"key_extractor failed ({type(exc).__name__}); keys not added for {len(pending) - start} entries", RuntimeWarning, stacklevel=2)
                return done
            for e, ks in zip(chunk, out):
                ks = [str(k).strip() for k in (ks or []) if str(k).strip()][:64 - e.keys]
                if ks:
                    _call(self._core.add_keys, e.id, [k[:2000] for k in ks])
                    done += 1
                self._keyed.add(e.id)
        return done

    def add_many(self, entries: Iterable[Mapping[str, Any]]) -> list[int]:
        """Add many entries in one call (one lock, one JSON hop; tokens counted on several cores).

        Each entry is a dict with ``role`` and ``content`` and optionally ``kind``, ``tool_name``,
        ``tool_call_id``, ``trust``, ``pinned``, ``importance``, ``tokens``, ``derived_from``. Tokens are
        counted in parallel inside Rust. A malformed entry (bad role, kind, field) is reported before anything is
        added. A rule violation found while adding (for example a pinned document) stops there and is NOT rolled
        back: the raised error carries ``.committed`` (ids already stored, in order) and ``.failed_index``, so a
        retry can resume with ``entries[err.failed_index + 1:]`` (after fixing or dropping the bad one), and
        :func:`~nutcracker_ai.diagnostics.partial_batch_alert` makes an alert out of it.
        """
        rows = [dict(e) for e in entries]
        for r in rows:
            if "timestamp" in r and not isinstance(r["timestamp"], (int, type(None))):
                r["timestamp"] = _epoch(r["timestamp"])
        for i, r in enumerate(rows):  # type errors are reported by field name; values are never echoed
            _validate_row(i, r)
            if r.get("trust") is None and r.get("kind") == "tool_result" and r.get("tool_name") in self._trusted_tools:
                r["trust"] = "trusted"
            if r.get("role") == "user" and r.get("kind") in (None, "message") and not r.get("importance"):
                r["importance"] = self._user_importance
        spec = None
        if self._counter is not None:
            for r in rows:
                if r.get("tokens") is None:
                    r["tokens"] = self._count(r["content"], None)[0]
        elif self._spec is not None:
            spec = self._spec
        args = (json.dumps(rows),)
        if spec is not None:
            args += (spec[0], spec[1], spec[2])
        return _call(self._core.add_many, *args)

    def system(self, text: str, *, pinned: bool = True, **kw) -> int:
        """A system prompt. Pinned (always first, never dropped) unless you say otherwise."""
        return self.add("system", text, pinned=pinned, **kw)

    def user(self, text: str, **kw) -> int:
        return self.add("user", text, **kw)

    def assistant(self, text: str, **kw) -> int:
        return self.add("assistant", text, **kw)

    def tool_call(self, tool_call_id: str, tool_name: str, arguments: str, **kw) -> int:
        """The assistant asking to run a tool. ``arguments`` is the text you want shown (usually JSON)."""
        return self.add("assistant", arguments, kind="tool_call", tool_name=tool_name, tool_call_id=tool_call_id, **kw)

    def tool_result(self, tool_call_id: str, tool_name: str, output: str, **kw) -> int:
        """Output of a tool. Untrusted by default (trusted for tools listed in ``trusted_tools``), wrapped in the view
        when untrusted, and the first thing cleared."""
        return self.add("tool", output, kind="tool_result", tool_name=tool_name, tool_call_id=tool_call_id, **kw)

    def document(self, text: str, **kw) -> int:
        """Retrieved or attached material (RAG chunk, file). Untrusted by default."""
        return self.add("user", text, kind="document", **kw)

    # ------------------------------------------------------------------ changing

    def correct(self, entry_id: int, content: str, *, tokens: Optional[int] = None) -> None:
        """Store a new revision of an entry. The old revision stays retrievable."""
        n, _ = self._count(content, tokens)
        _call(self._core.correct, entry_id, content, n)
        self._embedded.discard(entry_id)  # its old vectors no longer describe it (the core already dropped them)

    def quarantine(self, entry_id: int, reason: str) -> None:
        """Keep an entry (and everything derived from it) out of every view until released."""
        _call(self._core.quarantine, entry_id, reason)

    def release(self, entry_id: int) -> None:
        _call(self._core.release, entry_id)

    def pin(self, entry_id: int) -> None:
        _call(self._core.pin, entry_id)

    def unpin(self, entry_id: int) -> None:
        _call(self._core.unpin, entry_id)

    def supersede(self, old_id: int, new_id: int) -> None:
        """Record that ``new_id`` is a newer version of the fact in ``old_id`` (a revised approval, a corrected
        record). The old entry stays stored and may still appear, ranked down and labelled
        ``[SUPERSEDED by entry #new_id ...]`` so the model cannot mistake it for the current value. Journaled."""
        _call(self._core.supersede, old_id, new_id)

    def compact(self, entry_ids: Iterable[int], summary: str, *, tokens: Optional[int] = None, importance: int = 0) -> int:
        """Replace ``entry_ids`` with your ``summary`` in the view (get it from any LLM).

        The originals stay stored; if one of them is later quarantined the summary is dropped too and
        the remaining originals return. Returns the summary's id.
        """
        n, _ = self._count(summary, tokens)
        return _call(self._core.compact, list(entry_ids), summary, n, importance)

    def compact_with(self, entry_ids: Sequence[int], summarizer: Callable[[str], str], *, importance: int = 0) -> int:
        """Summarize ``entry_ids`` with ``summarizer(text) -> str`` (see :mod:`nutcracker_ai.summarizers`) and compact them."""
        ids = list(entry_ids)
        text = "\n\n".join(f"[#{i}]\n{self.restore(i)}" for i in ids)
        return self.compact(ids, summarizer(text), importance=importance)

    def compact_oldest(
        self,
        summarizer: Callable[[str], str],
        *,
        max_entries: int = 40,
        min_entries: int = 6,
        spare_recent: Optional[int] = None,
    ) -> Optional[int]:
        """Summarize the oldest entries that nothing protects, in one call. Returns the summary id (or None).

        Picks up to ``max_entries`` of the oldest entries that are not pinned, not already summarized, not a
        summary, not among the newest ``spare_recent`` (default ``keep_recent`` + 4), and not half of a tool
        pair whose other half is excluded. Run it when ``build()`` raised a ``CONTEXT_BUDGET_RISK`` alert, so
        history is summarized instead of dropped. Quarantined entries are skipped.
        """
        spare = self.policy.keep_recent + 4 if spare_recent is None else spare_recent
        view = self.build()
        covered = set(view.excluded_ids("COVERED_BY_SUMMARY"))
        pool = [
            e for e in self.entries()
            if not e.pinned and e.kind != "summary" and e.quarantined is None and e.id not in covered
        ]
        pool = pool[: max(0, len(pool) - spare)]
        calls = {e.tool_call_id for e in pool if e.kind == "tool_call"}
        results = {e.tool_call_id for e in pool if e.kind == "tool_result"}
        chosen = [e.id for e in pool if e.kind not in ("tool_call", "tool_result") or e.tool_call_id in (calls & results)]
        chosen = chosen[:max_entries]
        if len(chosen) < min_entries:
            return None
        return self.compact_with(chosen, summarizer)

    # ------------------------------------------------------------------ giving the model a way to get things back

    RESTORE_TOOL_NAME = "restore_context"

    def restore_tool(self, provider: Optional[str] = None) -> dict[str, Any]:
        """Tool definition that lets the MODEL ask for a cleared entry back by id.

        Cleared tool results and arguments carry a placeholder naming their id; without this tool the model
        has no way to act on it. ``provider`` is "anthropic" (default for Claude profiles), "google" or
        "openai"; it defaults to the model profile's provider. Answer the call with :meth:`run_restore_tool`
        and record the answer with ``tool_result`` (it is untrusted and wrapped like any tool output).
        """
        p = provider or self._profile.provider
        desc = (
            "Return the full stored text of an earlier conversation entry that was cleared or left out to save "
            "space. Use the id shown in the placeholder, for example 'stored as entry 42' or 'restore(42)'."
        )
        schema = {"type": "object", "properties": {"id": {"type": "integer", "description": "entry id"}}, "required": ["id"]}
        if p == "anthropic":
            return {"name": self.RESTORE_TOOL_NAME, "description": desc, "input_schema": schema}
        if p == "google":
            return {"function_declarations": [{"name": self.RESTORE_TOOL_NAME, "description": desc, "parameters": schema}]}
        return {"type": "function", "function": {"name": self.RESTORE_TOOL_NAME, "description": desc, "parameters": schema}}

    def run_restore_tool(self, arguments: Union[str, Mapping[str, Any]], *, max_chars: int = 20_000) -> str:
        """Execute a ``restore_context`` call from the model; returns the text to record as the tool result.

        Safe by construction: quarantined entries, and entries derived from them, are NEVER returned (a model
        or an injected instruction cannot undo a quarantine); unknown ids and malformed arguments produce a short
        error text, not an exception; output is capped at ``max_chars`` so one restore cannot blow the budget.
        """
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
            entry_id = args["id"]
            if isinstance(entry_id, bool) or not isinstance(entry_id, int):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            return "error: expected arguments like {\"id\": 42}"
        try:
            info = self.get(entry_id)
        except Exception:
            return f"error: no entry {entry_id}"
        if info.quarantined is not None:
            return f"error: entry {entry_id} is quarantined and cannot be restored"
        seen, todo = set(), list(info.derived_from) + list(info.covers)
        while todo:  # walk the lineage; no build() needed, so earlier views stay valid
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            src = self.get(n)
            if src.quarantined is not None:
                return f"error: entry {entry_id} derives from quarantined content and cannot be restored"
            todo += list(src.derived_from) + list(src.covers)
        text = self.restore(entry_id)
        if len(text) > max_chars:
            return text[:max_chars] + f"\n[... {len(text) - max_chars} more characters not shown; entry {entry_id} is {len(text)} characters]"
        return text

    # ------------------------------------------------------------------ optional embeddings

    def _chunks(self, text: str) -> list[str]:
        size = self._embed_chunk
        parts = [text[i : i + size] for i in range(0, len(text), size)] or [text]
        if len(parts) > self._embed_max_chunks:
            k = self._embed_max_chunks
            idx = sorted({round(i * (len(parts) - 1) / (k - 1)) for i in range(k)}) if k > 1 else [0]
            parts = [parts[i] for i in idx]
        return parts

    def _warn_embedder(self, exc: BaseException) -> None:
        self._embed_retry_at = time.monotonic() + 30.0
        warnings.warn(f"embedder failed ({type(exc).__name__}); search continues on keywords for 30 s", RuntimeWarning, stacklevel=4)

    def sync_embeddings(self, max_entries: Optional[int] = None) -> int:
        """Embed entries that have no vectors yet (or whose text was corrected). Returns how many were embedded.

        Called automatically by :meth:`search`; call it yourself after each turn to spread the cost, or once after
        ``load()``. Summaries and quarantined entries are skipped. Does nothing without an ``embedder``.
        """
        if self._embedder is None or time.monotonic() < self._embed_retry_at:
            return 0
        done = 0
        pending = [i for i in range(1, len(self) + 1) if i not in self._embedded]
        if max_entries is not None:
            pending = pending[:max_entries]
        batch: list[tuple[int, list[str]]] = []

        def flush() -> bool:
            nonlocal done
            if not batch:
                return True
            texts = [t for _, cs in batch for t in cs]
            try:
                vecs = self._embedder(texts)
                if len(vecs) != len(texts):
                    raise ValueError("embedder returned a different number of vectors than texts")
            except Exception as exc:
                self._warn_embedder(exc)
                batch.clear()
                return False
            pos = 0
            for eid, cs in batch:
                part = [list(map(float, v)) for v in vecs[pos : pos + len(cs)]]
                pos += len(cs)
                try:
                    _call(self._core.set_vectors, eid, part)
                except NutCrackerError as exc:
                    self._warn_embedder(exc)
                    batch.clear()
                    return False
                self._embedded.add(eid)
                done += 1
            batch.clear()
            return True

        for eid in pending:
            info = self.get(eid)
            if info.kind == "summary" or info.quarantined is not None:
                self._embedded.add(eid)
                continue
            batch.append((eid, self._chunks(self.restore(eid))))
            if sum(len(cs) for _, cs in batch) >= self._embed_batch and not flush():
                return done
        flush()
        return done

    def _embed_query(self, query: str) -> Optional[list[float]]:
        if time.monotonic() < self._embed_retry_at:
            return None
        self.sync_embeddings()
        try:
            v = self._embedder([query])[0]
            return [float(x) for x in v]
        except Exception as exc:
            self._warn_embedder(exc)
            return None

    SEARCH_TOOL_NAME = "search_context"

    def search_tool(self, provider: Optional[str] = None) -> dict[str, Any]:
        """Tool definition that lets the MODEL find WHICH stored entry holds a detail.

        ``restore_context`` needs an id; when a detail sits in one of hundreds of cleared results the model cannot
        know which. ``search_context`` takes words, a name or a number and returns ranked entry ids with a short snippet.
        Answer calls with :meth:`run_search_tool`.
        """
        p = provider or self._profile.provider
        desc = (
            "Find earlier conversation entries (including ones cleared or left out to save space) that match "
            "your words. Returns entry ids with a short snippet; then call restore_context with an id "
            "to read the whole entry. Keyword search: use distinctive words, names or numbers from what you remember."
        )
        schema = {"type": "object", "properties": {"query": {"type": "string", "description": "words, an identifier or a number that was in the entry"}}, "required": ["query"]}
        if p == "anthropic":
            return {"name": self.SEARCH_TOOL_NAME, "description": desc, "input_schema": schema}
        if p == "google":
            return {"function_declarations": [{"name": self.SEARCH_TOOL_NAME, "description": desc, "parameters": schema}]}
        return {"type": "function", "function": {"name": self.SEARCH_TOOL_NAME, "description": desc, "parameters": schema}}

    def search(self, query: str, limit: int = 5, *, channels: int = 15) -> list[SearchHit]:
        """Find stored entries by words, identifiers or a natural-language question — no exact text needed.

        Ranked keyword match + cosine similarity + a connection graph (call/result pairs, derived-from links,
        neighbouring turns, entries sharing an identifier), fused. Searches everything stored, including cleared,
        summarized and over-budget entries. Quarantined entries, anything derived from them, and summaries are never
        returned. Local, offline, no model call; cost grows with the matches of the query's rare words, not with the
        size of the session. ``channels`` is a bitmask for ablations: 1 keywords, 2 cosine, 4 graph, 8 embeddings (default all).
        """
        if not isinstance(query, str) or not query.strip():
            raise InvalidEntryError("INVALID_ENTRY", "query must be a non-empty string")
        qvec = None
        if self._embedder is not None and channels & 8:
            qvec = self._embed_query(_clean(query))
        rows = json.loads(_call(self._core.search, _clean(query), int(limit), int(channels), qvec))
        return [SearchHit(r["id"], r["kind"], r["role"], r["tool_name"], r["score"], tuple(r["channels"]), r["snippet"]) for r in rows]

    def run_search_tool(self, arguments: Union[str, Mapping[str, Any]], *, max_hits: int = 5) -> str:
        """Execute a ``search_context`` call from the model; returns the text to record as the tool result.

        Safe by construction (see :meth:`search`); errors are short texts, never exceptions. Each line names the entry
        id to pass to ``restore_context``.
        """
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
            q = args["query"]
            if not isinstance(q, str) or not q.strip():
                raise TypeError
        except (ValueError, KeyError, TypeError):
            return "error: expected arguments like {\"query\": \"words that were in the entry\"}"
        hits = self.search(q, limit=max(1, min(int(max_hits), 20)))
        if not hits:
            return "no matches (try fewer or different words, or an identifier such as a name or number)"
        out = []
        for h in hits:
            what = h.kind + (f" {h.tool_name}" if h.tool_name else "")
            out.append(f"entry {h.id} ({what}): ...{h.snippet}...")
        return "\n".join(out)

    # ------------------------------------------------------------------ reading

    def build(
        self,
        *,
        require: Optional[Sequence[Union[str, tuple[str, str]]]] = None,
        strict: bool = False,
        task: Optional[str] = None,
        query: Optional[str] = None,
        min_relevance: float = 0.0,
        query_weight: float = 0.6,
        time_range: Optional[tuple[Any, Any]] = None,
        time_strict: bool = False,
    ) -> View:
        """The view to send to the model, with a complete report of every decision.

        ``task`` / ``query`` turn on relevance ranking: what competes for the budget is ranked by how well it matches
        the task (and the current step), including two hops through shared identifiers (ticket -> project -> record),
        per token of cost; superseded entries rank down; the least relevant tool results are cleared first. With
        ``min_relevance`` > 0, unrelated entries are left out (reason ``NOT_RELEVANT``) instead of filling the budget.
        Pass ``task=""`` to use the pinned user entries as the task. ``time_range=(start, end)`` (Unix seconds,
        ``datetime`` or ``date``; see ``nutcracker_ai.timeparse.range_for``) ranks entries dated outside it down, or
        with ``time_strict=True`` leaves them out. ``view.report.focus.coverage`` says how much of what the task asks
        about is in the view; below 0.5 a warning suggests searching, asking, or answering "I don't know".
        Without ``task`` and ``query`` the view is exactly what earlier versions built.

        ``require`` lists facts that MUST be in the view, as text or ``(label, text)`` pairs. Each one is
        traced with :meth:`why_missing`; a missing one raises a critical ``REQUIRED_FACT_MISSING`` alert
        (and, with ``strict=True``, ``RequiredFactMissingError`` carrying the diagnoses). Alerts are in
        ``view.alerts`` and go to ``on_alert``.
        """
        with self._build_lock:  # keeps build order == sequence order, so explain() can never describe another build
            focus = None
            if time_range is not None and task is None and query is None:
                task = ""
            if task is not None or query is not None:
                if not 0.0 <= float(min_relevance) <= 1.0:
                    raise InvalidEntryError("INVALID_ENTRY", "min_relevance must be between 0 and 1")
                tr = None
                if time_range is not None:
                    lo, hi = _epoch(time_range[0]), _epoch(time_range[1], end=True)
                    if lo is None or hi is None or lo > hi:
                        raise InvalidEntryError("INVALID_ENTRY", "time_range must be (start, end) with start <= end")
                    tr = [lo, hi]
                focus = json.dumps({"task": task or "", "query": query or "", "query_weight": float(query_weight),
                                    "min_relevance": float(min_relevance), "time_range": tr,
                                    "time_strict": bool(time_strict)})
            raw = json.loads(_call(self._core.build, focus))
            self._seq += 1
            seq = self._seq
            view = self._make_view(raw, seq)
        diagnoses: list[Diagnosis] = []
        for n, item in enumerate(require or ()):
            label, needle = item if isinstance(item, tuple) else (f"required[{n}]", item)
            diagnoses.append(self.why_missing(needle, label=label, view=view))
        alerts = self.alerts(view, diagnoses=diagnoses)
        view.alerts = tuple(alerts)
        view.diagnoses = tuple(diagnoses)
        for a in alerts:
            self._emit(a)
        if strict and any(not d.present for d in diagnoses):
            err = RequiredFactMissingError(
                "REQUIRED_FACT_MISSING", f"{sum(not d.present for d in diagnoses)} required fact(s) are not in the view"
            )
            err.diagnoses = tuple(d for d in diagnoses if not d.present)
            raise err
        return view

    def _emit(self, alert: Alert) -> None:
        if self._on_alert is None:
            return
        try:
            self._on_alert(alert)
        except Exception as exc:  # a broken handler must not break the request path, but must not be silent
            warnings.warn(f"on_alert handler raised {type(exc).__name__}; ignored", RuntimeWarning, stacklevel=3)

    def _make_view(self, raw: dict[str, Any], seq: int) -> View:
        def explain() -> str:
            with self._build_lock:  # no build can slip in between the staleness check and the render
                if self._seq != seq:
                    raise StaleViewError("STALE_VIEW", "this view is out of date: the engine has built a newer one")
                return _call(self._core.explain)

        small = len(raw["items"]) + len(raw["excluded"]) <= 1000
        return View(raw, explain, explain() if small else None)

    # ------------------------------------------------------------------ diagnosis and alerts

    def why_missing(self, needle: str, *, label: Optional[str] = None, view: Optional[View] = None) -> Diagnosis:
        """Trace ``needle`` (a fact, as it appears in your text) through ingest, filtering, compaction,
        selection and clearing, and name the stage that removed it. See :mod:`nutcracker_ai.diagnostics`.

        The result never contains stored text or the needle (only a short digest of it and your ``label``).
        Deterministic: after ``save()``/``load()`` the same session gives the same diagnosis.
        """
        if not needle:
            raise InvalidEntryError("INVALID_ENTRY", "needle must not be empty")
        needle = _clean(needle)
        view = view if view is not None else self.build()
        hits = json.loads(_call(self._core.locate, needle))
        return diagnostics.diagnose(needle, label, hits, view, {i.id: i for i in view.items})

    def alerts(self, view: View, *, diagnoses: Sequence[Diagnosis] = ()) -> list[Alert]:
        """Structured alerts for ``view`` (also available as ``view.alerts`` after ``build()``)."""
        r = view.report
        rid = r.view_digest[:12]
        out: list[Alert] = []
        for d in diagnoses:
            if not d.present:
                ids = tuple(sorted({f.entry_id for f in d.findings if f.entry_id}))
                out.append(Alert(
                    "REQUIRED_FACT_MISSING", "critical", rid, d.findings[0].stage if d.findings else "ingest", ids,
                    f"required fact {d.label or d.needle_digest!r} is not in the view: " + ", ".join(sorted(set(d.codes))),
                    d.findings[0].action if d.findings else "", {"needle_digest": d.needle_digest, "codes": list(d.codes)},
                ))
        if r.clearing.get("type") == "degraded":
            shortened = tuple(i.id for i in view.items if i.state == "cleared")
            out.append(Alert(
                "BUDGET_DEGRADED", "warning", rid, "selection", shortened[:50],
                f"the recent entries did not fit the budget: {r.clearing['count']} recent tool entries were shortened for this view "
                f"only (saved {r.clearing['tokens_saved']} tokens)",
                "Raise max_input_tokens, lower keep_recent, or give the model restore_tool()/search_tool() to read them on demand.",
                {"count": r.clearing["count"], "tokens_saved": r.clearing["tokens_saved"]},
            ))
        budget_ids = view.excluded_ids("BUDGET")
        ratio = r.tokens_in_view / max(1, r.available_input_tokens)
        if ratio >= 0.9 or budget_ids or (r.estimate_only and ratio >= 0.8):
            out.append(Alert(
                "CONTEXT_BUDGET_RISK", "warning", rid, "selection", budget_ids[:50],
                f"view uses {r.tokens_in_view} of {r.available_input_tokens} tokens ({ratio:.0%})"
                + (f"; {len(budget_ids)} entries left out for budget" if budget_ids else "")
                + ("; counts are approximate" if r.estimate_only else ""),
                "Check the real count with check()/build_checked(), compact() older entries, or raise the budget.",
                {"ratio": round(ratio, 4), "excluded_for_budget": len(budget_ids), "estimate_only": r.estimate_only},
            ))
        tainted = view.excluded_ids("DERIVED_FROM_QUARANTINED")
        if tainted:
            out.append(Alert(
                "TAINT_PROPAGATION", "critical", rid, "filter", tainted[:50],
                f"{len(tainted)} entries were removed because they derive from quarantined content",
                "Review them with why_missing(); release the source if the quarantine was a mistake.",
                {"removed": len(tainted)},
            ))
        untrusted_summaries = tuple(i.id for i in view.items if i.kind == "summary" and i.trust == "untrusted")
        if untrusted_summaries:
            out.append(Alert(
                "TAINT_PROPAGATION", "warning", rid, "compaction", untrusted_summaries[:50],
                f"{len(untrusted_summaries)} summaries in the view were built from untrusted content (they are wrapped)",
                "Quarantine a source to remove every summary built from it.",
                {"untrusted_summaries": len(untrusted_summaries)},
            ))
        age = profiles.age_days(self._profile)
        if age > profiles.STALE_AFTER_DAYS:
            out.append(Alert(
                "PROVIDER_PROFILE_STALE", "warning", rid, "policy", (),
                f"model profile {self._profile.id!r} was read from provider documentation {age} days ago "
                f"(limit {profiles.STALE_AFTER_DAYS})",
                "Verify limits with the provider and profiles.register() an updated ModelProfile.",
                {"as_of": self._profile.as_of, "verified": self._profile.verified, "age_days": age},
            ))
        return out

    def request(self, view: Optional[View] = None, **options: Any) -> dict[str, Any]:
        """The request body for the model's provider (Claude, Gemini or OpenAI), built from the view.

        Options are forwarded to the provider adapter, for example ``cache=False`` for Anthropic.
        """
        view = view if view is not None else self.build()
        p = self._profile
        if p.provider == "anthropic":
            options.setdefault("min_cache_tokens", p.min_cache_tokens)
            return providers.to_anthropic(view, **options)
        if p.provider == "google":
            return providers.to_gemini(view, **options)
        return providers.to_openai(view, **options)

    def check(self, view: View, client: Any, *, tools: Optional[list] = None) -> CheckResult:
        """Count the view exactly with the provider's own endpoint and compare with the budget.

        ``tools`` (Anthropic tool definitions) are included in the count: the engine cannot see them, and
        they can take thousands of tokens.
        """
        p = self._profile
        if p.provider == "anthropic":
            actual = providers.anthropic_count(view, client, p.id, tools=tools)
        elif p.provider == "google":
            if tools:
                raise InvalidEntryError("INVALID_ENTRY", "tools= is only supported for Anthropic counting; use fixed_overhead_tokens")
            actual = providers.gemini_count(view, client, p.id)
        else:
            raise InvalidEntryError("INVALID_ENTRY", "no counting endpoint is wired for this provider")
        r = view.report
        return CheckResult(r.tokens_in_view, actual, r.available_input_tokens, actual <= r.available_input_tokens)

    def build_checked(
        self,
        client: Any,
        *,
        tools: Optional[list] = None,
        max_rounds: int = 3,
        headroom: float = 0.02,
        require: Optional[Sequence[Union[str, tuple[str, str]]]] = None,
        strict: bool = False,
    ) -> View:
        """Fail-closed ``build()``: counts the result with the provider and rebuilds smaller until it fits.

        Each round that does not fit tightens the input budget by the measured ratio (plus ``headroom``) and
        builds again. The stored policy is restored afterwards. If it still does not fit after ``max_rounds``
        rebuilds, ``BudgetExceededError`` is raised, so an over-limit request is never returned. The final
        ``CheckResult`` is ``view.check``. Costs one counting call per round (free on Anthropic, rate limited).
        """
        original = self.policy
        policy = original
        target = original.max_input_tokens - original.reserved_output_tokens  # the limit that matters is the ORIGINAL one, not the tightened one
        try:
            for round_no in range(max_rounds + 1):
                view = self.build(require=require, strict=strict)
                res = dataclasses.replace(self.check(view, client, tools=tools), available_tokens=target)
                res = dataclasses.replace(res, fits=res.actual_tokens <= target)
                view.check = res
                if res.fits:
                    return view
                if round_no == max_rounds:
                    break
                tight = int(view.report.tokens_in_view * (target / max(1, res.actual_tokens)) * (1.0 - headroom))
                if tight < 1:
                    break
                policy = dataclasses.replace(policy, max_input_tokens=tight + policy.reserved_output_tokens)
                self.policy = policy
            raise BudgetExceededError(
                "BUDGET_EXCEEDED",
                f"provider counts {res.actual_tokens} tokens but only {res.available_tokens} are available "
                f"after {max_rounds} rebuilds",
            )
        finally:
            if self.policy != original:
                self.policy = original

    def calibrate(self, client: Any, samples: Optional[Sequence[str]] = None, *, margin: float = 1.05) -> float:
        """Measure the provider's real token count against the built-in tokenizer and use it from now on.

        Uses ``samples`` or, by default, up to 20 of the longest entries of this session (truncated to
        4,000 characters). Returns the new scale. Affects entries added afterwards. Network calls: one per sample.
        """
        if self._spec is None:
            raise InvalidEntryError("INVALID_ENTRY", "calibrate needs a built-in tokenizer (tokenizer != None)")
        texts = list(samples) if samples is not None else self._sample_texts()
        if not texts:
            raise InvalidEntryError("INVALID_ENTRY", "nothing to calibrate on: add entries or pass samples")
        provider = counters.for_profile(self._profile, client)
        name = self._spec[0]
        theirs = sum(provider(t) for t in texts)
        ours = sum(_call(_core.count_tokens, name, t) for t in texts)
        scale = min(3.0, max(0.5, theirs / max(1, ours) * margin))
        self._spec = (name, scale, False)
        return scale

    def _sample_texts(self) -> list[str]:
        longest = sorted(self.entries(), key=lambda e: -e.tokens)[:20]
        return [self.restore(e.id)[:4000] for e in longest]

    def explain(self) -> str:
        """Text report of the most recent ``build()``."""
        return _call(self._core.explain)

    def restore(self, entry_id: int) -> str:
        """The original text of any entry (verified against its digest)."""
        return _call(self._core.restore, entry_id)

    def restore_revision(self, entry_id: int, revision: int) -> str:
        return _call(self._core.restore_revision, entry_id, revision)

    def get(self, entry_id: int) -> Entry:
        return Entry._from(json.loads(_call(self._core.get, entry_id)))

    def entries(self) -> list[Entry]:
        return [Entry._from(d) for d in json.loads(_call(self._core.entries))]

    def versions(self, entry_id: int) -> list[Version]:
        return [Version(**d) for d in json.loads(_call(self._core.versions, entry_id))]

    def history(self) -> list[str]:
        """One line per change ever made (never contains content)."""
        return list(_call(self._core.history))

    @property
    def policy(self) -> Policy:
        return Policy.from_dict(json.loads(_call(self._core.policy)))

    @policy.setter
    def policy(self, value: Policy) -> None:
        _call(self._core.set_policy, json.dumps(value.to_dict()))

    def __len__(self) -> int:
        return len(self._core)

    # ------------------------------------------------------------------ persistence

    def save(self, path: Optional[Union[str, "os.PathLike[str]"]] = None) -> Optional[str]:
        """Serialize the whole session (it contains your text). Writes to ``path`` or returns JSON."""
        data = _call(self._core.save)
        if path is None:
            return data
        # Sessions contain your text: create the file private (mkstemp is 0600) and swap it in atomically.
        target = os.path.abspath(os.fspath(path))
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".nutcracker-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return None

    @classmethod
    def load(
        cls,
        source: Union[str, "os.PathLike[str]"],
        *,
        model: Union[str, ModelProfile, None] = None,
        token_counter: Optional[TokenCounter] = None,
        tokenizer: Optional[str] = "auto",
        embedder: Optional[Callable[[list[str]], Sequence[Sequence[float]]]] = None,
    ) -> "NutCracker":
        """Load a session from a file path or from JSON returned by ``save()``.

        Vectors are not saved: pass ``embedder`` again and they are rebuilt lazily on the first search."""
        text = str(source)
        if not text.lstrip().startswith("{"):
            try:
                with open(source, encoding="utf-8") as f:
                    text = f.read()
            except UnicodeDecodeError:
                raise BadSessionError("BAD_SESSION", "the session file is not valid UTF-8 text; it is corrupt or not a session") from None
        loaded = _call(_core.Core.load, text)
        policy = Policy.from_dict(json.loads(_call(loaded.policy)))
        self = cls(model=model, policy=policy, token_counter=token_counter, tokenizer=tokenizer, embedder=embedder)
        self._core = loaded
        return self

    def __repr__(self) -> str:
        return f"NutCracker(model={self._profile.id!r}, entries={len(self)})"


_ROW_TYPES: dict[str, tuple] = {
    "role": (str,), "content": (str,), "kind": (str, type(None)), "tool_name": (str, type(None)),
    "tool_call_id": (str, type(None)), "trust": (str, type(None)), "pinned": (bool,), "importance": (int,),
    "tokens": (int, type(None)), "approx": (bool,), "derived_from": (list, tuple, type(None)),
    "timestamp": (int, type(None)), "version_key": (str, type(None)), "keys": (list, tuple, type(None)),
}


def _epoch(value: Any, *, end: bool = False) -> Optional[int]:
    """Unix seconds from int/float/datetime/date (a date means its start, or its last second with ``end``)."""
    import datetime as _dt
    if value is None:
        return None
    if isinstance(value, bool):
        raise InvalidEntryError("INVALID_ENTRY", "timestamp must be a number, datetime or date")
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, _dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=_dt.timezone.utc)
        return int(value.timestamp())
    if isinstance(value, _dt.date):
        t = _dt.datetime(value.year, value.month, value.day, tzinfo=_dt.timezone.utc)
        return int(t.timestamp()) + (86_399 if end else 0)
    raise InvalidEntryError("INVALID_ENTRY", "timestamp must be a number, datetime or date")


def _validate_row(i: int, row: Mapping[str, Any]) -> None:
    """Check field names and types before anything is stored. Messages name the field, never the value."""
    for k, v in row.items():
        types = _ROW_TYPES.get(k)
        if types is None:
            raise InvalidEntryError("INVALID_ENTRY", f"entry {i}: unknown field {k!r}")
        if not isinstance(v, types) or (isinstance(v, bool) and bool not in types and k in ("importance", "tokens")):
            raise InvalidEntryError("INVALID_ENTRY", f"entry {i}: field {k!r} must be {' or '.join(t.__name__ for t in types)}")
    for k in ("role", "content"):
        if k not in row:
            raise InvalidEntryError("INVALID_ENTRY", f"entry {i}: missing field {k!r}")


#: Backward-compatible name used before the project was called Nutcracker.
ContextEngine = NutCracker
