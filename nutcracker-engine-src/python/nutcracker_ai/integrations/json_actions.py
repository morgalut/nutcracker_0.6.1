"""Nutcracker for agents that speak a JSON-action text protocol instead of native tool calling.

Many agent loops (including the Nutcracker agent lab) never use the provider's tool API: the model replies with a JSON
object such as ``{"action": "open", "argument": "d-026"}`` and the loop appends the tool's output as a user message
``"TOOL RESULT: ..."``. Feeding those into Nutcracker with ``document()`` is what caused the V4/V5 regression:

* every tool output, the calculator's included, was wrapped as an *untrusted document*, and the model then kept its
  own earlier (wrong) guess over the calculator result in 12 of 19 runs where the guess was wrong;
* identical outputs (two ``NOT_FOUND``) were de-duplicated as documents, so the agent lost an observation;
* the engine was rebuilt from scratch at every step.

:class:`JsonActionSession` fixes all three. It keeps one engine for the whole run, stores each action/output pair as a
real tool call + tool result (so pairs travel together, are never de-duplicated, and can be cleared and restored),
marks deterministic tools (``trusted_tools``) as trusted, and renders the view back into exactly the same text protocol
the baseline uses, so the only differences the model sees are the ones you chose (wrapper label, selection).

>>> s = JsonActionSession(NutCracker(4000, tokenizer=None), trusted_tools={"calculate"})
>>> s.sync([{"role": "system", "content": "..."}, {"role": "user", "content": "task"}])  # doctest: +SKIP
>>> messages = s.messages()                                                              # doctest: +SKIP
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Optional, Sequence

from ..engine import NutCracker
from ..types import View

__all__ = ["JsonActionSession", "parse_action"]


def parse_action(text: str, action_key: str = "action") -> Optional[str]:
    """The action name in a JSON reply, or ``None`` if the reply is not a JSON object with that key."""
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return None
    if isinstance(obj, dict) and isinstance(obj.get(action_key), str) and obj[action_key]:
        return obj[action_key]
    return None


class JsonActionSession:
    """One Nutcracker engine for one agent run that uses a JSON-action protocol.

    Args:
        ctx: the engine (configure budget, ``wrap_label``, ``keep_recent`` there). ``trusted_tools`` given here are
            applied by this session; the engine's own ``trusted_tools`` also work.
        tool_prefix: how the loop marks a tool output in a user message.
        trusted_tools: actions whose output is deterministic and first-party (e.g. ``{"calculate"}``).
        final_actions: actions that end the run and have no tool output (e.g. ``{"finish"}``).
        pin_task: pin the first user message (the task) so it is never dropped.
        focus: rank by relevance to the task and the latest assistant action (``build(task=..., query=...)``).
        min_relevance: with ``focus``, leave out entries scoring below this instead of filling the budget.
    """

    def __init__(
        self,
        ctx: NutCracker,
        *,
        tool_prefix: str = "TOOL RESULT:",
        trusted_tools: Iterable[str] = (),
        final_actions: Iterable[str] = ("finish",),
        action_key: str = "action",
        pin_task: bool = True,
        focus: bool = False,
        min_relevance: float = 0.0,
    ) -> None:
        self.ctx = ctx
        self.tool_prefix = tool_prefix
        self.trusted = frozenset(trusted_tools)
        self.final = frozenset(final_actions)
        self.action_key = action_key
        self.pin_task = pin_task
        self.focus = focus
        self.min_relevance = float(min_relevance)
        self._seen = 0                      # history messages already ingested
        self._pending: Optional[tuple[str, str]] = None  # (call id, action) awaiting its output
        self._calls = 0
        self._task: Optional[str] = None
        self._last_action_text = ""
        self.view: Optional[View] = None

    # ------------------------------------------------------------------ ingest
    def sync(self, history: Sequence[Mapping[str, Any]]) -> None:
        """Add the messages of ``history`` not seen yet (the loop's own list is the source of truth)."""
        if len(history) < self._seen:
            raise ValueError("history shrank: a JsonActionSession follows one append-only run")
        for msg in history[self._seen:]:
            self._add(str(msg.get("role", "user")), str(msg.get("content", "")))
        self._seen = len(history)

    def _add(self, role: str, text: str) -> None:
        if role == "system":
            self.ctx.system(text)
            return
        if role == "assistant":
            self._close_pending()
            action = parse_action(text, self.action_key)
            self._last_action_text = text
            if action is not None and action not in self.final:
                self._calls += 1
                cid = f"a{self._calls}"
                self.ctx.tool_call(cid, action, text)
                self._pending = (cid, action)
            else:
                self.ctx.assistant(text)
            return
        if self._pending is not None and text.startswith(self.tool_prefix):
            cid, action = self._pending
            trust = "trusted" if action in self.trusted else None
            self.ctx.tool_result(cid, action, text, **({"trust": trust} if trust else {}))
            self._pending = None
            return
        self._close_pending()
        if text.startswith(self.tool_prefix):
            self.ctx.document(text)  # an output with no action before it: third-party content
        elif self._task is None:
            self._task = text
            self.ctx.user(text, pinned=self.pin_task)
        else:
            self.ctx.user(text)

    def _close_pending(self) -> None:
        # A call whose output never arrived stays a call; the engine renders a lone call as text, never an invalid pair.
        self._pending = None

    # ------------------------------------------------------------------ build + render
    def build(self, **kwargs: Any) -> View:
        if self.focus and "task" not in kwargs:
            kwargs.setdefault("task", self._task or "")
            kwargs.setdefault("query", self._last_action_text)
            kwargs.setdefault("min_relevance", self.min_relevance)
        self.view = self.ctx.build(**kwargs)
        return self.view

    def messages(self, history: Optional[Sequence[Mapping[str, Any]]] = None, **build_kwargs: Any) -> list[dict[str, str]]:
        """Sync ``history`` (if given), build, and render in the same text protocol as the input:
        system -> ``system``; tool calls and assistant text -> ``assistant``; tool results, documents, user text -> ``user``."""
        if history is not None:
            self.sync(history)
        view = self.build(**build_kwargs)
        out: list[dict[str, str]] = []
        for it in view.items:
            if it.role == "system":
                out.append({"role": "system", "content": it.content})
            elif it.kind == "tool_call" or it.role == "assistant":
                out.append({"role": "assistant", "content": it.content})
            else:
                out.append({"role": "user", "content": it.content})
        return out
