"""Parse `claude -p --output-format stream-json --verbose` output into per-run metrics.

Token numbers come from the provider's usage objects that Claude Code relays:
  * per API call: assistant message `usage` (deduplicated by message id; one call can stream several lines)
  * per run: the final `result` message (`modelUsage` per model, `usage`, `total_cost_usd`)
"""
from __future__ import annotations

import json
from collections import Counter
from typing import Iterable

MARK = "[nutcracker]"


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text_of(b.get("text", b.get("content", ""))) for b in content if isinstance(b, dict))
    return ""


def parse(lines: Iterable[str]) -> dict:
    m = {
        "init": {}, "result": None, "calls": 0, "peak_context": 0, "sum_context": 0, "sum_output_calls": 0,
        "tool_calls": Counter(), "nutcracker_tool_calls": 0, "shrunk_results": 0, "tool_result_chars": 0,
        "parse_errors": 0, "subagent_calls": 0, "subagent_tool_calls": Counter(), "task_calls": Counter(),
    }
    seen: dict[str, dict] = {}
    sub_seen: dict[str, dict] = {}
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            m["parse_errors"] += 1
            continue
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            m["init"] = {
                "model": ev.get("model"),
                "version": ev.get("claude_code_version") or ev.get("version"),
                "tools": ev.get("tools") or [],
                "mcp_servers": ev.get("mcp_servers") or [],
                "plugins": ev.get("plugins") or [],
            }
        elif t == "assistant":
            msg = ev.get("message") or {}
            mid = msg.get("id") or f"anon{len(seen)}"
            in_sub = bool(ev.get("parent_tool_use_id"))  # message from inside a subagent
            if msg.get("usage"):
                if in_sub:
                    sub_seen[mid] = msg["usage"]
                else:
                    seen[mid] = msg["usage"]  # last line of a streamed message carries the final usage
            for b in msg.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    name = b.get("name", "?")
                    (m["subagent_tool_calls"] if in_sub else m["tool_calls"])[name] += 1
                    if "nutcracker" in name.lower():
                        m["nutcracker_tool_calls"] += 1
                    if name in ("Task", "Agent") and not in_sub:
                        m["task_calls"][str((b.get("input") or {}).get("subagent_type", "?"))] += 1
        elif t == "user":
            if ev.get("parent_tool_use_id"):
                continue  # tool results inside a subagent never reach the main context
            for b in (ev.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    txt = _text_of(b.get("content"))
                    m["tool_result_chars"] += len(txt)
                    if MARK in txt:
                        m["shrunk_results"] += 1
        elif t == "result":
            m["result"] = ev
    for u in seen.values():
        ctx = (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
        m["calls"] += 1
        m["sum_context"] += ctx
        m["peak_context"] = max(m["peak_context"], ctx)
        m["sum_output_calls"] += u.get("output_tokens") or 0
    m["subagent_calls"] = len(sub_seen)
    m["tool_calls"] = dict(m["tool_calls"])
    m["subagent_tool_calls"] = dict(m["subagent_tool_calls"])
    m["task_calls"] = dict(m["task_calls"])
    return m


def totals(m: dict) -> dict:
    """Run totals from the final result message (provider-reported), with a per-call fallback."""
    r = m.get("result") or {}
    out = {
        "cost_usd": r.get("total_cost_usd"), "turns": r.get("num_turns"), "is_error": bool(r.get("is_error")),
        "subtype": r.get("subtype"), "duration_ms": r.get("duration_ms"),
        "permission_denials": len(r.get("permission_denials") or []),
        "input_tokens": 0, "cache_creation_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0, "source": None,
    }
    mu = r.get("modelUsage") or {}
    out["cost_by_model"] = {k: round(v.get("costUSD") or 0, 6) for k, v in mu.items()}
    if mu:
        out["source"] = "result.modelUsage"
        for v in mu.values():
            out["input_tokens"] += v.get("inputTokens") or 0
            out["cache_creation_tokens"] += v.get("cacheCreationInputTokens") or 0
            out["cache_read_tokens"] += v.get("cacheReadInputTokens") or 0
            out["output_tokens"] += v.get("outputTokens") or 0
    elif r.get("usage"):
        u = r["usage"]
        out["source"] = "result.usage"
        out["input_tokens"] = u.get("input_tokens") or 0
        out["cache_creation_tokens"] = u.get("cache_creation_input_tokens") or 0
        out["cache_read_tokens"] = u.get("cache_read_input_tokens") or 0
        out["output_tokens"] = u.get("output_tokens") or 0
    elif m.get("calls"):
        out["source"] = "assistant.usage (sum)"
        out["input_tokens"] = m["sum_context"]
        out["output_tokens"] = m["sum_output_calls"]
    out["all_input_tokens"] = out["input_tokens"] + out["cache_creation_tokens"] + out["cache_read_tokens"]
    return out


def plugin_signals(m: dict) -> dict:
    init = m.get("init") or {}
    servers = [s.get("name", "") if isinstance(s, dict) else str(s) for s in init.get("mcp_servers", [])]
    connected = [
        s for s in init.get("mcp_servers", [])
        if isinstance(s, dict) and "nutcracker" in s.get("name", "").lower() and s.get("status") in (None, "connected")
    ]
    plugins = [p.get("name", "") if isinstance(p, dict) else str(p) for p in init.get("plugins", [])]
    return {
        "server_listed": any("nutcracker" in s.lower() for s in servers),
        "server_connected": bool(connected),
        "tools_listed": any("nutcracker" in t.lower() for t in init.get("tools", [])),
        "plugin_listed": any("nutcracker" in p.lower() for p in plugins),
        "hook_fired": m.get("shrunk_results", 0) > 0,
        "tool_used": m.get("nutcracker_tool_calls", 0) > 0,
    }
