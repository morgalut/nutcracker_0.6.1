"""LangChain bridge (needs ``langchain-core``): move messages in and out of a ``NutCracker``.

>>> from nutcracker_ai.integrations.langchain import add_messages, to_messages
>>> ids = add_messages(engine, history)      # HumanMessage / AIMessage / ToolMessage / SystemMessage
>>> prompt_messages = to_messages(engine.build())
"""
from __future__ import annotations

import json
from typing import Any, Iterable

from ..engine import NutCracker
from ..types import View


def _lc():
    try:
        from langchain_core import messages as m
    except ImportError as e:  # pragma: no cover
        raise ImportError("pip install langchain-core") from e
    return m


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for b in content or []:
        if isinstance(b, str):
            parts.append(b)
        elif isinstance(b, dict) and b.get("type") == "text":
            parts.append(b.get("text", ""))
    return "".join(parts)


def add_messages(engine: NutCracker, messages: Iterable[Any], *, pin_system: bool = True) -> list[int]:
    """Add LangChain messages to the engine; returns the new entry ids in order."""
    ids: list[int] = []
    for m in messages:
        t = getattr(m, "type", None)
        text = _text(m.content)
        if t == "system":
            ids.append(engine.system(text, pinned=pin_system))
        elif t == "human":
            ids.append(engine.user(text))
        elif t == "ai":
            if text.strip():
                ids.append(engine.assistant(text))
            for tc in getattr(m, "tool_calls", None) or []:
                ids.append(engine.tool_call(tc["id"], tc["name"], json.dumps(tc.get("args", {}))))
        elif t == "tool":
            ids.append(engine.tool_result(m.tool_call_id, getattr(m, "name", None) or "tool", text))
        else:
            raise ValueError(f"unsupported LangChain message type: {t!r}")
    return ids


def to_messages(view: View) -> list[Any]:
    """The view as LangChain messages (tool calls become ``AIMessage.tool_calls``)."""
    m = _lc()
    out: list[Any] = []
    for it in view.items:
        if it.role == "system":
            out.append(m.SystemMessage(content=it.content))
        elif it.kind == "tool_call":
            try:
                args = json.loads(it.content)
            except ValueError:
                args = {"_raw": it.content}
            if not isinstance(args, dict):
                args = {"_raw": it.content}
            out.append(m.AIMessage(content="", tool_calls=[{"name": it.tool_name or "tool", "args": args, "id": it.tool_call_id}]))
        elif it.kind == "tool_result":
            out.append(m.ToolMessage(content=it.content, tool_call_id=it.tool_call_id or "", name=it.tool_name))
        elif it.role == "assistant":
            out.append(m.AIMessage(content=it.content))
        else:
            out.append(m.HumanMessage(content=it.content))
    return out
