"""``AsyncNutCracker``: the same engine for ``asyncio`` programs.

Every method that can take noticeable time (``build``, ``add_many``, ``save``, ``load``, token counting, network
calls) is awaitable and runs in a worker thread; the Rust core releases the Python GIL, so while a large
``build()`` runs your event loop and other tasks keep going, and several sessions use several cores.

Cheap methods (``user``, ``assistant``, ``pin`` ...) stay plain and synchronous: they take microseconds and
an ``await`` would cost more than the work. Everything is safe to call from many tasks at once: the core
serializes access internally. Order between concurrent writers is whatever order they win the lock in, so
if order matters, ``await`` one before starting the next.
"""
from __future__ import annotations

import asyncio
import inspect
import os
from functools import partial
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional, Sequence, Union

from . import counters, providers
from ._engine.budget import apply_budget_check, budget_error, check_result, tighten_policy
from ._engine.tokens import calibration_scale
from .engine import NutCracker
from .errors import BudgetExceededError as BudgetExceededError, InvalidEntryError
from .types import CheckResult, View


async def _maybe(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


class AsyncNutCracker:
    """Async facade over :class:`NutCracker` (same constructor)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._sync = NutCracker(*args, **kwargs)

    @property
    def sync(self) -> NutCracker:
        """The underlying synchronous engine (shares all state)."""
        return self._sync

    def __getattr__(self, name: str) -> Any:  # cheap methods and properties pass straight through
        return getattr(self._sync, name)

    def __len__(self) -> int:
        return len(self._sync)

    def __repr__(self) -> str:
        return f"Async{self._sync!r}"

    # ---- awaitable, run off the event loop -------------------------------------------------------
    async def add_many(self, entries: Iterable[Mapping[str, Any]]) -> list[int]:
        rows = list(entries)
        return await asyncio.to_thread(self._sync.add_many, rows)

    async def build(self, **kwargs: Any) -> View:
        """Same options as :meth:`NutCracker.build` (``require=``, ``strict=``)."""
        return await asyncio.to_thread(partial(self._sync.build, **kwargs))

    async def entries(self) -> list:
        """All entries' metadata (a full scan: off the event loop)."""
        return await asyncio.to_thread(self._sync.entries)

    async def search(self, query: str, limit: int = 5) -> Any:
        """Async :meth:`NutCracker.search`."""
        return await asyncio.to_thread(partial(self._sync.search, query, limit))

    async def why_missing(self, needle: str, **kwargs: Any) -> Any:
        """Async :meth:`NutCracker.why_missing` (scans every stored revision, so it runs in a worker thread)."""
        return await asyncio.to_thread(partial(self._sync.why_missing, needle, **kwargs))

    async def build_checked(
        self,
        client: Any,
        *,
        tools: Optional[list] = None,
        max_rounds: int = 3,
        headroom: float = 0.02,
        **build_kwargs: Any,
    ) -> View:
        """Async fail-closed build: see :meth:`NutCracker.build_checked`. ``client`` must be an async client."""
        eng = self._sync
        original = eng.policy
        policy = original
        target = original.max_input_tokens - original.reserved_output_tokens
        try:
            for round_no in range(max_rounds + 1):
                view = await self.build(**build_kwargs)
                res = apply_budget_check(view, await self.check(view, client, tools=tools), target)
                if res.fits:
                    return view
                if round_no == max_rounds:
                    break
                policy = tighten_policy(policy, view, res, target, headroom)
                if policy is None:
                    break
                eng.policy = policy
            raise budget_error(res, max_rounds)
        finally:
            if eng.policy != original:
                eng.policy = original

    async def request(self, view: Optional[View] = None, **options: Any) -> dict[str, Any]:
        view = view if view is not None else await self.build()
        return self._sync.request(view, **options)

    async def restore(self, entry_id: int) -> str:
        return await asyncio.to_thread(self._sync.restore, entry_id)

    async def save(self, path: Optional[Union[str, "os.PathLike[str]"]] = None) -> Optional[str]:
        return await asyncio.to_thread(self._sync.save, path)

    @classmethod
    async def load(cls, source: Union[str, "os.PathLike[str]"], **kwargs: Any) -> "AsyncNutCracker":
        """Load a saved session. Pass ``audit_path`` again to resume file-backed audit."""
        engine = await asyncio.to_thread(NutCracker.load, source, **kwargs)
        self = cls.__new__(cls)
        self._sync = engine
        return self

    async def compact_with(
        self,
        entry_ids: Sequence[int],
        summarizer: Callable[[str], Union[str, Awaitable[str]]],
        *,
        importance: int = 0,
    ) -> int:
        """Summarize with a sync or async summarizer (see :mod:`nutcracker_ai.summarizers`) and compact."""
        ids = list(entry_ids)
        parts = await asyncio.gather(*(self.restore(i) for i in ids))
        text = "\n\n".join(f"[#{i}]\n{t}" for i, t in zip(ids, parts))
        if inspect.iscoroutinefunction(summarizer):
            summary = await summarizer(text)
        else:
            summary = await _maybe(await asyncio.to_thread(summarizer, text))
        return await asyncio.to_thread(self._sync.compact, ids, summary, importance=importance)

    async def check(self, view: View, client: Any, *, tools: Optional[list] = None) -> CheckResult:
        """Count the view with the provider. Pass an *async* client (``AsyncAnthropic`` / ``genai.Client``)."""
        p = self._sync.profile
        if p.provider == "anthropic":
            actual = await providers.aanthropic_count(view, client, p.id, tools=tools)
        elif p.provider == "google":
            actual = await providers.agemini_count(view, client, p.id)
        else:
            raise InvalidEntryError("INVALID_ENTRY", "no counting endpoint is wired for this provider")
        return check_result(view, actual)

    async def calibrate(self, client: Any, samples: Optional[Sequence[str]] = None, *, margin: float = 1.05) -> float:
        """Async :meth:`NutCracker.calibrate`: sample counts are requested concurrently (async client)."""
        eng = self._sync
        if eng._spec is None:
            raise InvalidEntryError("INVALID_ENTRY", "calibrate needs a built-in tokenizer (tokenizer != None)")
        texts = list(samples) if samples is not None else await asyncio.to_thread(eng._sample_texts)
        if not texts:
            raise InvalidEntryError("INVALID_ENTRY", "nothing to calibrate on: add entries or pass samples")
        from . import _core

        p = eng.profile
        if p.provider == "anthropic":
            counts = await asyncio.gather(
                *(client.messages.count_tokens(model=p.id, messages=[{"role": "user", "content": t}]) for t in texts),
                client.messages.count_tokens(model=p.id, messages=[{"role": "user", "content": "."}]),
            )
            base = counts[-1].input_tokens
            theirs = sum(max(1, c.input_tokens - base + 1) for c in counts[:-1])
        elif p.provider == "google":
            counts = await asyncio.gather(*(client.aio.models.count_tokens(model=p.id, contents=t) for t in texts))
            theirs = sum(c.total_tokens for c in counts)
        else:
            raise InvalidEntryError("INVALID_ENTRY", f"no counting endpoint for provider {p.provider!r}")
        name = eng._spec[0]
        ours = sum(await asyncio.gather(*(asyncio.to_thread(_core.count_tokens, name, t) for t in texts)))
        scale = calibration_scale(theirs, ours, margin)
        eng._spec = (name, scale, False)
        return scale
