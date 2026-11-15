"""Turn a :class:`~nutcracker_ai.View` into the request shape each provider expects.

Each function returns plain dicts, so you can pass them straight to the official SDKs
(``client.messages.create(**to_anthropic(view), model=..., max_tokens=...)``). The shapes are validated in
this project's tests against the SDKs' own request types (Anthropic ``MessageParam``/``TextBlockParam``,
OpenAI ``ChatCompletionMessageParam``, Google ``types.Content``); they have not been sent to the live APIs.

What the adapters do for you
----------------------------
* Put each tool result directly after its tool call, as every provider requires.
* Turn a tool call with no matching result (or the reverse) into plain text instead of an invalid request.
* Merge consecutive messages of the same role where the provider needs alternation.
* Anthropic only: add ``cache_control`` breakpoints (see :func:`to_anthropic`).

Known limit: provider-private fields are not stored, for example Anthropic *thinking blocks* (which must
be passed back unmodified together with tool results when extended thinking is on) and Gemini thought
signatures. If you use those features, keep those blocks yourself and splice them into the request.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from .errors import UnsupportedConversationError
from .types import View

# Intermediate form: list of (role, [parts]); a part is a tuple tagged by its first element.
#   ("text", text, idx) | ("call", id, name, args_text, idx) | ("result", id, name, text, idx)
# idx is the index of the source item in view.items (used to place cache breakpoints).


def _turns(view: View) -> tuple[list[str], list[tuple[str, list[tuple]]]]:
    items = view.items
    calls = {i.tool_call_id: n for n, i in enumerate(items) if i.kind == "tool_call"}
    results = {i.tool_call_id: n for n, i in enumerate(items) if i.kind == "tool_result"}
    system: list[str] = []
    turns: list[tuple[str, list[tuple]]] = []
    last = len(items) - 1
    for n, it in enumerate(items):
        if it.role == "system":
            system.append(it.content)
        elif it.kind == "tool_call":
            rn = results.get(it.tool_call_id)
            if rn is not None and rn > n:
                r = items[rn]
                turns.append(("assistant", [("call", it.tool_call_id, it.tool_name or "tool", it.content, n)]))
                turns.append(("user", [("result", it.tool_call_id, it.tool_name or "tool", r.content, rn)]))
            elif rn is None and n == last:  # pending call: the caller will answer it
                turns.append(("assistant", [("call", it.tool_call_id, it.tool_name or "tool", it.content, n)]))
            else:
                turns.append(("assistant", [("text", f"[tool call {it.tool_name}: {it.content}]", n)]))
        elif it.kind == "tool_result":
            cn = calls.get(it.tool_call_id)
            if cn is None or cn > n:
                turns.append(("user", [("text", f"[tool result {it.tool_name or ''}]\n{it.content}", n)]))
            # else: already emitted right after its call
        else:
            role = "assistant" if it.role == "assistant" else "user"
            turns.append((role, [("text", it.content, n)]))
    return system, turns


def _merge(turns: list[tuple[str, list[tuple]]]) -> list[tuple[str, list[tuple]]]:
    out: list[tuple[str, list[tuple]]] = []
    for role, parts in turns:
        if out and out[-1][0] == role:
            out[-1][1].extend(parts)
        else:
            out.append((role, list(parts)))
    return out


def _refuse_if_thinking_with_tools(view: View, provider: str) -> None:
    """Extended thinking + tool use needs the provider's private blocks passed back unmodified. We do not
    store them, so sending a rebuilt history would be rejected or, worse, accepted with state silently lost."""
    if any(i.kind in ("tool_call", "tool_result") for i in view.items):
        raise UnsupportedConversationError(
            "UNSUPPORTED_CONVERSATION",
            f"{provider}: thinking is on and the history contains tool calls. Provider thinking state "
            "(thinking blocks / thought signatures) is not stored by Nutcracker, so this history cannot be "
            "rebuilt faithfully. Turn thinking off, or keep the provider's own message objects for those turns.",
        )


def _args_dict(text: str) -> dict[str, Any]:
    try:
        v = json.loads(text)
    except ValueError:
        return {"_raw": text}
    return v if isinstance(v, dict) else {"_raw": text}


def to_anthropic(
    view: View, *, cache: bool = True, min_cache_tokens: int = 1024, thinking: bool = False
) -> dict[str, Any]:
    """``{"system": [...], "messages": [...]}`` for ``client.messages.create``.

    Tool-call arguments must be a JSON object (as text); anything else is sent as ``{"_raw": text}``.

    Cache breakpoints (``cache=True``): Anthropic caches the exact prefix up to a ``cache_control`` marker
    (up to 4 per request; minimum 512-4096 tokens depending on the model, so ``min_cache_tokens`` is a
    parameter; a cache write costs 1.25x the input price and a read 0.1x or less). Breakpoints are only
    added once a previous ``build()`` shows a stable prefix (``report.reused_prefix_items > 0``), so a
    first request never pays for a write that nothing will read. One marker goes after the system prompt
    and one after the stable prefix. Because clearing in this library is sticky, that prefix stays valid
    from turn to turn. Anthropic looks back at most 20 blocks from a marker; for long conversations
    add your own marker nearer the end.

    ``thinking=True`` declares that extended thinking is on for this request; histories that contain tool
    calls are then refused with ``UnsupportedConversationError`` (see module docstring).
    """
    if thinking:
        _refuse_if_thinking_with_tools(view, "anthropic")
    system, turns = _turns(view)
    reused = view.report.reused_prefix_items
    blocks_by_msg: list[tuple[str, list[dict[str, Any]]]] = []
    for role, parts in _merge(turns):
        results = [p for p in parts if p[0] == "result"]
        rest = [p for p in parts if p[0] != "result"]
        content: list[dict[str, Any]] = []
        for p in results + rest:  # tool_result blocks must come first in a user message
            if p[0] == "text":
                content.append({"type": "text", "text": p[1], "_i": p[2]})
            elif p[0] == "call":
                content.append({"type": "tool_use", "id": p[1], "name": p[2], "input": _args_dict(p[3]), "_i": p[4]})
            else:
                content.append({"type": "tool_result", "tool_use_id": p[1], "content": p[3], "_i": p[4]})
        blocks_by_msg.append((role, content))

    sys_blocks: list[dict[str, Any]] = [{"type": "text", "text": "\n\n".join(system)}] if system else []
    if cache and reused > 0:
        sys_tokens = sum(i.tokens for i in view.items if i.role == "system")
        if sys_blocks and sys_tokens >= min_cache_tokens:
            sys_blocks[-1]["cache_control"] = {"type": "ephemeral"}
        if view.report.reused_prefix_tokens >= min_cache_tokens:
            best = None
            for _, content in blocks_by_msg:
                for b in content:
                    if b["_i"] < reused and (best is None or b["_i"] >= best["_i"]):
                        best = b
            if best is not None and best["_i"] > -1:
                best["cache_control"] = {"type": "ephemeral"}
    messages = []
    for role, content in blocks_by_msg:
        for b in content:
            b.pop("_i", None)
        messages.append({"role": role, "content": content})
    out: dict[str, Any] = {"messages": messages}
    if sys_blocks:
        out["system"] = sys_blocks
    return out


def to_openai(view: View, **_ignored: Any) -> dict[str, Any]:
    """``{"messages": [...]}`` for Chat Completions. System entries become ``system`` messages.

    OpenAI caches stable prompt prefixes automatically (1024 tokens or more, per a provider-docs mirror;
    check OpenAI's own page for current numbers), so no markers are needed. This library keeps the prefix
    stable between builds, which is what makes those hits possible.
    """
    system, turns = _turns(view)
    messages: list[dict[str, Any]] = []
    if system:
        messages.append({"role": "system", "content": "\n\n".join(system)})
    for role, parts in turns:
        for p in parts:
            if p[0] == "text":
                messages.append({"role": role, "content": p[1]})
            elif p[0] == "call":
                messages.append(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{"id": p[1], "type": "function", "function": {"name": p[2], "arguments": p[3]}}],
                    }
                )
            else:
                messages.append({"role": "tool", "tool_call_id": p[1], "content": p[3]})
    return {"messages": messages}


def to_gemini(view: View, *, thinking: bool = False, **_ignored: Any) -> dict[str, Any]:
    """``{"contents": [...], "config": {"system_instruction": str}}`` for ``client.models.generate_content``.

    Gemini caches stable prefixes implicitly (minimum 2,048-4,096 tokens depending on the model); the
    cached amount is reported in ``usage.total_cached_tokens``. Tool-call arguments must be a JSON object
    (as text); anything else is sent as ``{"_raw": text}``. ``thinking=True`` refuses histories with tool
    calls, because Gemini thought signatures are not stored.
    """
    if thinking:
        _refuse_if_thinking_with_tools(view, "gemini")
    system, turns = _turns(view)
    contents = []
    for role, parts in _merge(turns):
        out_parts: list[dict[str, Any]] = []
        for p in parts:
            if p[0] == "text":
                out_parts.append({"text": p[1]})
            elif p[0] == "call":
                out_parts.append({"function_call": {"id": p[1], "name": p[2], "args": _args_dict(p[3])}})
            else:
                out_parts.append({"function_response": {"id": p[1], "name": p[2], "response": {"output": p[3]}}})
        contents.append({"role": "model" if role == "assistant" else "user", "parts": out_parts})
    out: dict[str, Any] = {"contents": contents}
    if system:
        out["config"] = {"system_instruction": "\n\n".join(system)}
    return out


def anthropic_count(view: View, client: Any, model: str, *, tools: Optional[list] = None) -> int:
    """Exact input-token count of what ``to_anthropic(view)`` would send, via Anthropic's counting endpoint.

    Compare with ``view.report.tokens_in_view`` to see how far the estimate is off, and raise the
    counter's ``scale`` or shrink ``max_input_tokens`` if it is optimistic. Not run against the live API.
    """
    req = to_anthropic(view, cache=False)
    if tools:
        req["tools"] = tools
    return client.messages.count_tokens(model=model, **req).input_tokens


def gemini_count(view: View, client: Any, model: str) -> int:
    """Exact input-token count for ``to_gemini(view)`` via ``client.models.count_tokens``."""
    req = to_gemini(view)
    return client.models.count_tokens(model=model, contents=req["contents"]).total_tokens


async def aanthropic_count(view: View, client: Any, model: str, *, tools: Optional[list] = None) -> int:
    """Async twin of :func:`anthropic_count` for ``anthropic.AsyncAnthropic``."""
    req = to_anthropic(view, cache=False)
    if tools:
        req["tools"] = tools
    return (await client.messages.count_tokens(model=model, **req)).input_tokens


async def agemini_count(view: View, client: Any, model: str) -> int:
    """Async twin of :func:`gemini_count`; ``client`` is a ``google.genai.Client`` (uses ``client.aio``)."""
    req = to_gemini(view)
    return (await client.aio.models.count_tokens(model=model, contents=req["contents"])).total_tokens
