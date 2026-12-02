"""``NutCracker``: the synchronous engine. The asyncio twin is :class:`nutcracker_ai.aio.AsyncNutCracker`."""
from __future__ import annotations

import datetime
import json
import os
import threading
import warnings
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, Union

from . import _core, counters, diagnostics, profiles, providers
from ._engine.alerts import collect_alerts
from ._engine.budget import apply_budget_check, budget_error, check_result, tighten_policy
from ._engine.compaction import select_oldest
from ._engine.config import default_policy
from ._engine.core_gateway import call as _call, clean as _clean
from ._engine.enrichment import EmbeddingIndex, KeyEnricher
from ._engine.ingest import _epoch, _validate_row
from ._engine.model_tools import restore_definition, run_restore, run_search, search_definition
from ._engine.persistence import load_session, read_session, save_session
from ._engine.tokens import TokenCounter, calibration_scale, count_tokens, tokenizer_spec
from ._engine.view_service import attach_diagnostics, encode_focus, require_present
from .diagnostics import Alert, Diagnosis
from .errors import (
    BadSessionError as BadSessionError,
    BudgetExceededError as BudgetExceededError,
    InvalidEntryError,
    InvalidPolicyError,
    NutCrackerError as NutCrackerError,
    RequiredFactMissingError as RequiredFactMissingError,
    StaleViewError,
    translate as translate,
)
from .profiles import ModelProfile
from .types import CheckResult, ClearToolResults, Entry, Policy, SearchHit, Version, View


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
            audit_path: optional audit file (local Unix filesystem only); content changes are recorded before publication.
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
        self._embeddings = EmbeddingIndex(embedder, embed_chunk_chars, embed_max_chunks, embed_batch)
        self._user_importance = int(user_importance)
        self._trusted_tools = frozenset(str(t) for t in trusted_tools)
        self._key_enricher = KeyEnricher(key_extractor)
        if fixed_overhead_tokens < 0:
            raise InvalidEntryError("INVALID_POLICY", "fixed_overhead_tokens must not be negative")
        self._on_alert = on_alert
        self._build_lock = threading.RLock()
        self._profile = profiles.get(model)
        if policy is None:
            policy = default_policy(
                self._profile, max_input_tokens, fixed_overhead_tokens, reserved_output_tokens,
                per_message_overhead_tokens, keep_recent, clear_tool_results, wrap_untrusted,
                dedupe_documents, wrap_label, keep_recent_max_tokens,
            )
        self._counter = token_counter
        self._spec = tokenizer_spec(self._profile, token_counter, tokenizer, tokenizer_scale)
        self._seq = 0
        path = None if audit_path is None else os.fspath(audit_path)
        self._core = _call(_core.Core, json.dumps(policy.to_dict()), path)

    @property
    def profile(self) -> ModelProfile:
        return self._profile

    # ------------------------------------------------------------------ counting

    def _count(self, text: str, tokens: Optional[int]) -> tuple[Optional[int], bool]:
        """(tokens, approximate) for one text."""
        return count_tokens(text, tokens, self._counter, self._spec)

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
        self._key_enricher.mark_keyed(entry_id)
        self._embeddings.invalidate(entry_id)

    def sync_keys(self, max_entries: Optional[int] = None, *, batch: int = 32) -> int:
        """Run ``key_extractor`` over entries that have no keys yet; returns how many got keys.

        Call it after each turn (cheap when nothing is new) or once after ``load()``. Summaries, quarantined entries
        and entries the extractor returns nothing for are skipped. If the extractor raises, a RuntimeWarning is issued
        and the remaining entries are left for the next call.
        """
        return self._key_enricher.sync(
            max_entries,
            batch,
            entries=self.entries,
            restore=self.restore,
            add_keys=lambda entry_id, keys: _call(self._core.add_keys, entry_id, keys),
        )

    def add_many(self, entries: Iterable[Mapping[str, Any]]) -> list[int]:
        """Add many entries in one call (one lock, one JSON hop; tokens counted on several cores).

        Each entry is a dict with ``role`` and ``content`` and optionally ``kind``, ``tool_name``,
        ``tool_call_id``, ``trust``, ``pinned``, ``importance``, ``tokens``, ``derived_from``. Tokens are
        counted in parallel inside Rust. A malformed entry (bad role, kind, field) is reported before anything is
        added. A rule violation found while adding (for example a pinned document) stops there and is NOT rolled
        back: the raised error carries ``.committed`` (ids already stored, in order) and ``.failed_index``, so a
        retry can resume with ``entries[err.failed_index + 1:]`` after dropping a rejected entry.
        For ``AuditUncertainError``, the failed entry was not added. After reconciling the audit store
        and resuming with auditing enabled, retry from ``entries[err.failed_index:]``.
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
        self._embeddings.invalidate(entry_id)  # its old vectors no longer describe it (the core already dropped them)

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
        chosen = select_oldest(self.entries(), covered, spare, max_entries)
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
        return restore_definition(provider or self._profile.provider, self.RESTORE_TOOL_NAME)

    def run_restore_tool(self, arguments: Union[str, Mapping[str, Any]], *, max_chars: int = 20_000) -> str:
        """Execute a ``restore_context`` call from the model; returns the text to record as the tool result.

        Safe by construction: quarantined entries, and entries derived from them, are NEVER returned (a model
        or an injected instruction cannot undo a quarantine); unknown ids and malformed arguments produce a short
        error text, not an exception; output is capped at ``max_chars`` so one restore cannot blow the budget.
        """
        return run_restore(arguments, max_chars, self.get, self.restore)

    # ------------------------------------------------------------------ optional embeddings

    def _chunks(self, text: str) -> list[str]:
        return self._embeddings.chunks(text)

    def sync_embeddings(self, max_entries: Optional[int] = None) -> int:
        """Embed entries that have no vectors yet (or whose text was corrected). Returns how many were embedded.

        Called automatically by :meth:`search`; call it yourself after each turn to spread the cost, or once after
        ``load()``. Summaries and quarantined entries are skipped. Does nothing without an ``embedder``.
        """
        return self._embeddings.sync(
            max_entries,
            entry_count=lambda: len(self),
            get=self.get,
            restore=self.restore,
            chunks=self._chunks,
            set_vectors=lambda entry_id, vectors: _call(self._core.set_vectors, entry_id, vectors),
        )

    SEARCH_TOOL_NAME = "search_context"

    def search_tool(self, provider: Optional[str] = None) -> dict[str, Any]:
        """Tool definition that lets the MODEL find WHICH stored entry holds a detail.

        ``restore_context`` needs an id; when a detail sits in one of hundreds of cleared results the model cannot
        know which. ``search_context`` takes words, a name or a number and returns ranked entry ids with a short snippet.
        Answer calls with :meth:`run_search_tool`.
        """
        return search_definition(provider or self._profile.provider, self.SEARCH_TOOL_NAME)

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
        if self._embeddings.enabled and channels & 8:
            qvec = self._embeddings.embed_query(_clean(query), sync=self.sync_embeddings)
        rows = json.loads(_call(self._core.search, _clean(query), int(limit), int(channels), qvec))
        return [SearchHit(r["id"], r["kind"], r["role"], r["tool_name"], r["score"], tuple(r["channels"]), r["snippet"]) for r in rows]

    def run_search_tool(self, arguments: Union[str, Mapping[str, Any]], *, max_hits: int = 5) -> str:
        """Execute a ``search_context`` call from the model; returns the text to record as the tool result.

        Safe by construction (see :meth:`search`); errors are short texts, never exceptions. Each line names the entry
        id to pass to ``restore_context``.
        """
        return run_search(arguments, max_hits, self.search)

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
            focus = encode_focus(task, query, min_relevance, query_weight, time_range, time_strict)
            raw = json.loads(_call(self._core.build, focus))
            self._seq += 1
            seq = self._seq
            view = self._make_view(raw, seq)
        diagnoses, alerts = attach_diagnostics(view, require, self.why_missing, self.alerts)
        for a in alerts:
            self._emit(a)
        if strict:
            require_present(diagnoses)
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
        return collect_alerts(view, diagnoses, self._profile)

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
        return check_result(view, actual)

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
                res = apply_budget_check(view, self.check(view, client, tools=tools), target)
                if res.fits:
                    return view
                if round_no == max_rounds:
                    break
                policy = tighten_policy(policy, view, res, target, headroom)
                if policy is None:
                    break
                self.policy = policy
            raise budget_error(res, max_rounds)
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
        scale = calibration_scale(theirs, ours, margin)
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

    def close_audit(self) -> None:
        """Release the audit file lock and refuse further audited writes on this engine.

        Reads, builds and saves remain available. Repeated calls and calls on an unaudited
        engine have no effect.
        """
        _call(self._core.close_audit)

    def save(self, path: Optional[Union[str, "os.PathLike[str]"]] = None) -> Optional[str]:
        """Serialize the whole session (it contains your text). Writes to ``path`` or returns JSON."""
        return save_session(self._core, path)

    @classmethod
    def load(
        cls,
        source: Union[str, "os.PathLike[str]"],
        *,
        model: Union[str, ModelProfile, None] = None,
        token_counter: Optional[TokenCounter] = None,
        tokenizer: Optional[str] = "auto",
        embedder: Optional[Callable[[list[str]], Sequence[Sequence[float]]]] = None,
        audit_path: Optional[Union[str, "os.PathLike[str]"]] = None,
    ) -> "NutCracker":
        """Load a session from a file path or from JSON returned by ``save()``.

        Pass ``embedder`` again to rebuild vectors lazily on the first search.
        Audit configuration is not saved. Pass ``audit_path`` on every load that should
        record the load and subsequent content changes. File-backed audit requires a
        local Unix filesystem.
        """
        text = read_session(source)  # read once, so both replays below see the same session
        try:
            core, policy = load_session(text)
        except InvalidPolicyError:
            if audit_path is None:
                raise
            # An audited load reports a bad saved policy as BAD_SESSION, before it opens the audit file.
            load_session(text, audit_path)
            raise
        # Validate the options before the audited load records the load and locks the audit file.
        self = cls(model=model, policy=policy, token_counter=token_counter, tokenizer=tokenizer, embedder=embedder)
        if audit_path is not None:
            core, _ = load_session(text, audit_path)
        self._core = core
        return self

    def __repr__(self) -> str:
        return f"NutCracker(model={self._profile.id!r}, entries={len(self)})"


#: Backward-compatible name used before the project was called Nutcracker.
ContextEngine = NutCracker
