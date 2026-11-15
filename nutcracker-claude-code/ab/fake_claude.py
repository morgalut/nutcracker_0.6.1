#!/usr/bin/env python3
"""A stand-in for `claude -p ... --output-format stream-json`, used ONLY to test the harness offline.

It solves the task with the reference solution, runs the task's real command, and (in arm B, when
--plugin-dir is given) passes that output through the REAL plugin hook and makes one real MCP
grep_context call, so the harness, hook statistics and checkers are exercised end to end.
Token numbers it reports are synthetic: proportional to the characters the "model" would have seen.
Modes via FAKE_MODE: solve (default) | fail (leave the task unsolved) | crash (no result line).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ab.tasks import suites  # noqa: E402

BASH_LIMIT = 30000  # Claude Code truncates long Bash output in the baseline too


def emit(obj):
    print(json.dumps(obj), flush=True)


def main():
    args = sys.argv[1:]
    if args == ["--version"]:
        print("0.0.0-fake (Claude Code)")
        return
    prompt = args[args.index("-p") + 1]
    plugin = "--plugin-dir" in args
    model = args[args.index("--model") + 1] if "--model" in args else "fake"
    mode = os.environ.get("FAKE_MODE_B" if plugin else "FAKE_MODE_A", os.environ.get("FAKE_MODE", "solve"))
    task = next(t for suite in suites().values() for t in suite.values() if prompt.startswith(t.prompt))
    name = task.name
    cwd = Path.cwd()
    sid = "fake" + os.urandom(6).hex()
    emit({"type": "system", "subtype": "init", "session_id": sid, "model": model, "claude_code_version": "0.0.0-fake",
          "tools": ["Bash", "Read", "Edit"] + (["mcp__plugin_nutcracker_nutcracker__grep_context"] if plugin else []),
          "mcp_servers": [{"name": "plugin:nutcracker:nutcracker", "status": "connected"}] if plugin or os.environ.get("FAKE_CONTAMINATE") else []})
    if mode == "crash":
        sys.exit(1)
    r = subprocess.run([sys.executable, *task.main_cmd], cwd=cwd, capture_output=True, text=True)
    seen = (r.stdout + r.stderr)[:BASH_LIMIT]
    extra_calls = 0
    if plugin:
        payload = {"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_use_id": "toolu_fake1",
                   "tool_input": {"command": " ".join(task.main_cmd)}, "tool_response": {"stdout": r.stdout, "stderr": r.stderr}}
        h = subprocess.run([os.environ.get("NUTCRACKER_PYTHON", sys.executable), str(ROOT / "scripts" / "nc_hook.py")],
                           input=json.dumps(payload), capture_output=True, text=True)
        if h.stdout.strip():
            seen = json.loads(h.stdout)["hookSpecificOutput"]["updatedToolOutput"]
            ref = seen.split("stored as ")[1].split(".")[0]
            req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grep_context", "arguments": {"ref": ref, "pattern": "error|500|FEATURE_"}}}
            g = subprocess.run([os.environ.get("NUTCRACKER_PYTHON", sys.executable), str(ROOT / "scripts" / "nc_mcp.py")],
                               input=json.dumps(req) + "\n", capture_output=True, text=True)
            got = json.loads(g.stdout)["result"]["content"][0]["text"][:4000]
            extra_calls = 1
    emit({"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "id": "toolu_fake1", "name": "Bash", "input": {}}],
                                           "usage": {"input_tokens": 3000, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 50}}})
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_fake1", "content": seen}]}})
    ctx = 3000 + len(seen) // 4
    calls = [ctx]
    if extra_calls:
        emit({"type": "assistant", "message": {"id": "m2", "content": [{"type": "tool_use", "id": "toolu_fake2", "name": "mcp__plugin_nutcracker_nutcracker__grep_context", "input": {}}],
                                               "usage": {"input_tokens": 200, "cache_creation_input_tokens": len(seen) // 4, "cache_read_input_tokens": 3000, "output_tokens": 40}}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_fake2", "content": [{"type": "text", "text": got}]}]}})
        ctx += len(got) // 4
        calls.append(ctx)
    if mode == "solve":
        task.solve(cwd)
    emit({"type": "assistant", "message": {"id": "m3", "content": [{"type": "text", "text": "done"}],
                                           "usage": {"input_tokens": 100, "cache_creation_input_tokens": ctx - calls[-1] + 100, "cache_read_input_tokens": calls[-1], "output_tokens": 30}}})
    tin = sum(calls) + ctx
    cost = tin * 3e-6 + 120 * 15e-6
    emit({"type": "result", "subtype": "success", "is_error": False, "num_turns": 2 + extra_calls, "total_cost_usd": cost, "duration_ms": 10,
          "permission_denials": [], "result": "done",
          "modelUsage": {model: {"inputTokens": 3300, "cacheCreationInputTokens": tin // 3, "cacheReadInputTokens": tin - tin // 3 - 3300, "outputTokens": 120, "costUSD": cost}}})


if __name__ == "__main__":
    main()
