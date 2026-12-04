#!/usr/bin/env python3
"""Minimal stdio MCP server (no SDK dependency): restore / grep / search over stored tool output.

Speaks newline-delimited JSON-RPC 2.0 as the MCP stdio transport requires.
Only reads session files; the hook is the only writer (saves are atomic renames).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nc_ledger as ledger  # noqa: E402
import nc_store as store  # noqa: E402

<<<<<<< HEAD

def engine_python() -> str | None:
    """The interpreter that has the engine, in scripts/run.sh's order: NUTCRACKER_PYTHON, then the setup venv."""
    home = os.environ.get("NUTCRACKER_HOME") or os.path.join(os.path.expanduser("~"), ".nutcracker")
    for cand in (os.environ.get("NUTCRACKER_PYTHON"), os.path.join(home, "venv", "bin", "python"),
                 os.path.join(home, "venv", "Scripts", "python.exe")):
        if cand and os.path.isfile(cand):
            return cand
    return None


def relaunch_with_engine() -> None:
    """.mcp.json starts this with a plain python3/python (no `sh`, so it also works on Windows without Git Bash on
    PATH). If that interpreter lacks the engine, hand over to the one that has it; stdin/stdout are inherited."""
    import importlib.util
    import subprocess

    if os.environ.get("NUTCRACKER_RELAUNCHED"):
        return
    try:  # the runtime this plugin needs; an older nutcracker_ai on the system Python does not count
        if importlib.util.find_spec("nutcracker_ai.outputs") is not None:
            return
    except (ImportError, ValueError):
        pass
    target = engine_python()
    if not target or os.path.realpath(target) == os.path.realpath(sys.executable):
        return
    env = dict(os.environ, NUTCRACKER_RELAUNCHED="1")
    try:
        # -I: a stray PYTHONPATH (e.g. pointing at an old engine) must not shadow the venv's engine
        sys.exit(subprocess.call([target, "-I", os.path.abspath(__file__), *sys.argv[1:]], env=env))
    except OSError:
        return  # broken venv: serve anyway; tool calls report the missing engine

=======
>>>>>>> release/plugin-v0.7.0
def _plugin_version() -> str:
    try:
        manifest = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".claude-plugin", "plugin.json")
        with open(manifest, encoding="utf-8") as f:
<<<<<<< HEAD
            return str(json.load(f)["version"])
=======
            return str(json.load(f).get("version") or "unknown")
>>>>>>> release/plugin-v0.7.0
    except Exception:
        return "unknown"


<<<<<<< HEAD
SERVER_INFO = {"name": "nutcracker", "version": _plugin_version()}
# Sent once at initialize; Claude Code adds it to the system prompt, so Claude knows what the plugin does
# even when the user asks about it before any output was shortened.
INSTRUCTIONS = (
    "Nutcracker is a Claude Code plugin that saves context: large output from Bash, Grep, Glob, WebFetch, WebSearch "
    "and MCP tools is stored locally (NUTCRACKER_HOME, default ~/.nutcracker) and replaced by a short GIST that starts "
    "with '[nutcracker]' and names a ref like nc:3f9a2c1b:42. The gist is not the full output: when you need lines that "
    "are not shown, use grep_context(ref, pattern) or restore_context(ref, start_line, end_line); use search_context "
    "to find earlier stored output. Nothing is lost and nothing leaves the machine. Read/Edit/Write output is never "
    "shortened. User commands: /nutcracker:setup (one-time engine install), /nutcracker:doctor (diagnose), "
    "/nutcracker:savings (recorded output reductions and estimated input-token dollar value), "
    "/nutcracker:quick (run a routine request on Haiku). In Codex, only commands run through the Nutcracker "
    "skill's wrapper are captured; other tool outputs are not intercepted. Dollar values are reference estimates, "
    "not measured bill savings. Set NUTCRACKER_DISABLE=1 to turn capture off."
)
=======
SERVER_INFO = {"name": "nutcracker", "version": _plugin_version()}  # one source of truth: plugin.json
>>>>>>> release/plugin-v0.7.0
DEFAULT_PROTOCOL = "2025-06-18"
DEFAULT_MAX_CHARS = 20_000

TOOLS = [
    {
        "name": "restore_context",
        "description": (
            "Return stored tool output that Nutcracker shortened to save context. Use the ref from the "
            "'[nutcracker] ... stored as nc:xxxx:N' note. Prefer a line range (start_line/end_line) or "
            "grep_context over restoring everything; output is capped."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": 'e.g. "nc:3f9a2c1b:42"'},
                "start_line": {"type": "integer", "minimum": 1, "description": "first line, 1-based (default 1)"},
                "end_line": {"type": "integer", "minimum": 1, "description": "last line, inclusive (default: end)"},
            },
            "required": ["ref"],
        },
    },
    {
        "name": "grep_context",
        "description": "Regex search inside one stored tool output; returns matching lines with line numbers and context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string"},
                "pattern": {"type": "string", "description": "Python regular expression (case-insensitive)"},
                "context": {"type": "integer", "minimum": 0, "maximum": 10, "description": "lines around each match (default 2)"},
                "max_matches": {"type": "integer", "minimum": 1, "maximum": 200, "description": "default 40"},
            },
            "required": ["ref", "pattern"],
        },
    },
    {
        "name": "search_context",
        "description": (
            "Search all tool output stored in this session (words, identifiers or a question). "
            "Returns refs with snippets; follow up with grep_context or restore_context."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "ref": {"type": "string", "description": "any ref from this session, to pick the session (default: most recent)"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "description": "default 5"},
            },
            "required": ["query"],
        },
    },
]

_cache: dict[str, tuple[float, object]] = {}


def engine_for(path):
    key, mtime = str(path), path.stat().st_mtime
    hit = _cache.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    ctx = store.load_engine(path)
    _cache[key] = (mtime, ctx)
    return ctx


def stored_text(ref: str) -> str:
    path, entry_id = store.parse_ref(ref)
    with store.locked(path):
        return store.checked_restore(engine_for(path), path, entry_id)


def cap(text: str) -> str:
    max_chars = store.env_int("NUTCRACKER_RESTORE_MAX_CHARS", DEFAULT_MAX_CHARS)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"\n[truncated at {max_chars:,} chars; ask for a narrower line range]"


def restore_context(args: dict) -> str:
    lines = stored_text(args["ref"]).splitlines()
    start = max(1, int(args.get("start_line") or 1))
    end = min(len(lines), int(args.get("end_line") or len(lines)))
    if start > end:
        return f"empty range: the output has {len(lines)} lines"
    body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, end + 1))
    return cap(f"[{args['ref']} lines {start}-{end} of {len(lines)}]\n{body}")


def grep_context(args: dict) -> str:
    lines = stored_text(args["ref"]).splitlines()
    try:
        rx = re.compile(args["pattern"], re.IGNORECASE)
    except re.error as e:
        return f"error: bad pattern: {e}"
    ctx_n = min(10, max(0, int(args.get("context", 2))))
    limit = min(200, max(1, int(args.get("max_matches", 40))))
    hits = [i for i, l in enumerate(lines) if rx.search(l)]
    if not hits:
        return f"no matches in {len(lines)} lines"
    shown, out, last = hits[:limit], [], -1
    for i in shown:
        lo, hi = max(0, i - ctx_n), min(len(lines) - 1, i + ctx_n)
        if lo > last + 1 and out:
            out.append("--")
        for j in range(max(lo, last + 1), hi + 1):
            out.append(f"{j + 1}{':' if j == i else '-'} {lines[j]}")
        last = hi
    more = f" (showing first {limit})" if len(hits) > limit else ""
    return cap(f"[{len(hits)} matches{more}]\n" + "\n".join(out))


def search_context(args: dict) -> str:
    if args.get("ref"):
        path, _ = store.parse_ref(args["ref"])
    else:
        path = store.latest_session()
        if path is None:
            return "nothing stored yet"
    ctx = engine_for(path)
    hits = ctx.search(args["query"], int(args.get("limit") or 5))
    prefix = path.stem[:8]
    rows, seen = [], set()
    for h in hits:
        if h.kind != "tool_result":
            continue
        eid = store.owner_id(path, h.id)  # a hit in part 3 of a split output names the whole output
        if eid in seen:
            continue
        seen.add(eid)
        rows.append(f"nc:{prefix}:{eid}  [{h.tool_name}]  {h.snippet[:200]}")
    return "\n".join(rows) or "no matches"


def log_call(name: str, args: dict, out_chars: int, is_error: bool) -> None:
    """One JSON line per tool call (sizes only), next to the session file the call used: read by the A/B harness."""
    try:
        ref = args.get("ref")
        path = store.parse_ref(ref)[0] if ref else store.latest_session()
        if path is None:
            return
        row = {"tool": name, "ref": ref, "out_chars": out_chars, "error": is_error,
               "ts": int(time.time()), "event_id": uuid.uuid4().hex}
        ledger.record({"event": "restore", "session": path.stem, **row})
        fd = os.open(path.with_suffix(".mcp.jsonl"), os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:
        pass


HANDLERS = {"restore_context": restore_context, "grep_context": grep_context, "search_context": search_context}


def handle(msg: dict):
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:
        return None  # notification (e.g. notifications/initialized)
    if method == "initialize":
        version = (msg.get("params") or {}).get("protocolVersion") or DEFAULT_PROTOCOL
        result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO,
                  "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = msg.get("params") or {}
        fn = HANDLERS.get(params.get("name"))
        if fn is None:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "unknown tool"}}
        args = params.get("arguments") or {}
        try:
            text, is_error = fn(args), False
        except (KeyError, ValueError, LookupError, PermissionError) as e:
            text, is_error = f"error: {e}", True
        except Exception as e:  # keep the server alive
            text, is_error = f"error: {type(e).__name__}: {e}", True
        log_call(params.get("name"), args, len(text), is_error)
        result = {"content": [{"type": "text", "text": text}], "isError": is_error}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> None:
    relaunch_with_engine()
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # Windows defaults to the ANSI code page
        except (AttributeError, ValueError):
            pass
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle(msg) if isinstance(msg, dict) else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
