#!/usr/bin/env python3
"""Claude Code hook for the Nutcracker plugin. One script, dispatched on the hook event:

  PreToolUse (Bash)  wrap the command so its output is stored and summarized BEFORE Claude Code sees it (the main
                     mechanism: Claude Code's own 2 KB preview of large output wins over PostToolUse replacement)
  PostToolUse        shrink large output of other tools (Grep, Glob, WebFetch, WebSearch, MCP tools)
  SessionStart       prune old sessions; tell the user when the engine is not installed
  --emit             called by a wrapped command to print its gist (or its output, when small)

Contract: this script must never break Claude Code. Any problem -> exit 0 with no output,
which leaves the original tool output untouched. Output is replaced ONLY after the full
text has been saved, so nothing is lost.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nc_store as store  # noqa: E402

# Never shrink these: file contents Claude edits against, its own writes, and our own restore tools.
# Plugin MCP tools are exposed as mcp__plugin_<plugin>_<server>__<tool>.
WRAP_MARK = "# nutcracker-wrap"
TOOL_PREFIX = os.environ.get("NUTCRACKER_TOOL_PREFIX", "mcp__plugin_nutcracker_nutcracker__")
SKIP_TOOLS = {"Read", "Edit", "MultiEdit", "Write", "NotebookEdit", "NotebookRead", "TodoWrite", "ExitPlanMode"}


def tool_text(payload: dict) -> str | None:
    resp = payload.get("tool_response", payload.get("tool_output"))
    if resp is None:
        return None
    if isinstance(resp, str):
        return resp
    if isinstance(resp, list):  # MCP content blocks
        texts = [b.get("text", "") for b in resp if isinstance(b, dict) and b.get("type") == "text"]
        if texts and len(texts) == len(resp):
            return "\n".join(texts)
        return None  # images or other blocks: leave alone
    if isinstance(resp, dict):
        if "stdout" in resp or "stderr" in resp:  # Bash
            out, err = resp.get("stdout") or "", resp.get("stderr") or ""
            return out if not err else (out + ("\n" if out else "") + "[stderr]\n" + err)
        for key in ("content", "result", "output", "text"):  # Grep (content mode), WebFetch, generic
            if isinstance(resp.get(key), str) and resp[key]:
                return resp[key]
        if isinstance(resp.get("filenames"), list):  # Glob, Grep (files mode)
            return "\n".join(map(str, resp["filenames"]))
        if isinstance(resp.get("content"), list):  # MCP-style result object
            texts = [b.get("text", "") for b in resp["content"] if isinstance(b, dict) and b.get("type") == "text"]
            if texts and len(texts) == len(resp["content"]):
                return "\n".join(texts)
            return None
    return json.dumps(resp, ensure_ascii=False, indent=1)


def log_stats(session_id: str, row: dict) -> None:
    """One JSON line per shrunk output (sizes only, no content): read by the A/B harness."""
    try:
        path = store.session_path(session_id).with_suffix(".stats.jsonl")
        fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:
        pass


def post_tool_use(payload: dict) -> dict | None:
    tool = payload.get("tool_name") or ""
    if tool in SKIP_TOOLS or "nutcracker" in tool.lower():
        return None
    if tool == "Bash" and WRAP_MARK in str((payload.get("tool_input") or {}).get("command", "")):
        return None
    text = tool_text(payload)
    if not text:
        return None
    tin = payload.get("tool_input") or {}
    replacement = shrink(payload.get("session_id") or "", tool, text,
                         payload.get("tool_use_id") or f"{tool}-{os.getpid()}-{id(payload)}",
                         json.dumps(tin, ensure_ascii=False), json.dumps(tin, sort_keys=True) if tin else None)
    if replacement is None:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": replacement}}


# Commands whose output IS the content the model asked to read (files, diffs): never summarize those below
# Claude Code's own persistence limit; a gist would only make the model read the same thing again.
DISPLAY_CMD = re.compile(r"(^|[;&|]\s*|\bthen\s+|\bdo\s+)(cat|head|sed\s+-n|nl|less|more|bat|diff|git\s+(diff|show|log\s+-p)|awk\s+'NR)\b")
CODE_LINE = re.compile(r"^\s*(def |class |import |from \S+ import |return\b|if |elif |else:|for |while |try:|except|with |@|\}|\{|#include|function |const |let |var |public |private )")
PERSIST_LIMIT_CHARS = 30_000  # above this Claude Code shows only a 2 KB preview; our gist is better there


def looks_like_code(text: str) -> bool:
    lines = [l for l in text.splitlines()[:400] if l.strip()]
    if len(lines) < 20:
        return False
    return sum(1 for l in lines if CODE_LINE.match(l)) / len(lines) > 0.25


def _cmd_index(session_id: str):
    return store.session_path(session_id).with_suffix(".cmds.json")


def shrink(session_id: str, tool: str, text: str, call_id: str, args: str, command: str | None = None) -> str | None:
    """Store text in the session and return a compact stand-in, or None when it is not worth it.

    Same command as an earlier stored run -> a change report against that run.
    Otherwise -> header + gist. Outputs under NUTCRACKER_MIN_TOKENS (or 1/2 of it for reruns) pass through.
    """
    approx_tokens = len(text) // 4
    min_tokens = store.env_int("NUTCRACKER_MIN_TOKENS", 4000)
    if approx_tokens < min_tokens // 2:
        return None
    if len(text) <= PERSIST_LIMIT_CHARS and ((command and DISPLAY_CMD.search(command)) or looks_like_code(text)):
        return None  # the model asked to read this; give it the real text
    path = store.session_path(session_id)
    key = (command or "").strip()
    with store.locked(path):
        index = {}
        try:
            index = json.loads(_cmd_index(session_id).read_text())
        except Exception:
            pass
        prev_id = index.get(key) if key else None
        if prev_id is None and approx_tokens < min_tokens:
            return None
        ctx = store.load_engine(path)
        entry_id = store.store_output(ctx, path, call_id, tool, args, text)
        prev_text = None
        if prev_id is not None:
            try:
                prev_text = store.restore_output(ctx, path, int(prev_id))
            except Exception:
                prev_text = None
        ctx.save(str(path))
        if key:
            index[key] = entry_id
            tmp = _cmd_index(session_id).with_suffix(".tmp")
            tmp.write_text(json.dumps(index))
            os.replace(tmp, _cmd_index(session_id))

    ref = store.make_ref(session_id, entry_id)
    n_lines = text.count("\n") + 1
    t = TOOL_PREFIX
    how = (
        f'For details: {t}grep_context(ref="{ref}", pattern="...") or {t}restore_context(ref="{ref}", start_line=N, end_line=M). '
        + (f"Or ask the nutcracker:investigator subagent a precise question about {ref}. " if DELEGATE else "")
    )
    body, kind = None, "gist"
    if prev_text is not None:
        d = store.delta(prev_text, text)
        if d is not None:
            body, kind = d, "delta"
            header = (f"[nutcracker] {tool} output ({n_lines:,} lines, ~{approx_tokens:,} tokens) compared with the previous run of "
                      f"the same command ({store.make_ref(session_id, int(prev_id))}). Full output stored as {ref}.\n" + how)
    if body is None:
        if approx_tokens < min_tokens:
            return None
        body = store.gist(
            text,
            head=store.env_int("NUTCRACKER_GIST_HEAD", 15),
            tail=store.env_int("NUTCRACKER_GIST_TAIL", 20),
            signals=store.env_int("NUTCRACKER_GIST_SIGNALS", 12),
        )
        header = (
            f"[nutcracker] {tool} output was ~{approx_tokens:,} tokens ({n_lines:,} lines). This is a GIST, not the full output; "
            f"lines in the middle are NOT shown. Full output stored as {ref}.\n" + how
            + " Re-running a cheap command piped through grep/head works too."
        )
    replacement = header + "\n" + body
    if len(replacement) >= len(text) * 0.8:
        return None  # not worth it
    log_stats(session_id, {"tool": tool, "ref": ref, "kind": kind, "orig_chars": len(text), "gist_chars": len(replacement), "lines": n_lines})
    return replacement


def pre_tool_use(payload: dict) -> dict | None:
    """Wrap a Bash command so its output is captured and summarized BEFORE Claude Code sees it.

    Claude Code persists large Bash output to a file and shows only a 2 KB preview; that path also wins over
    PostToolUse replacement. Wrapping keeps the command in the same shell (cd/export still persist), merges
    stderr into stdout, and preserves the exit code. Small output is printed unchanged.
    """
    if payload.get("tool_name") != "Bash" or os.environ.get("NUTCRACKER_WRAP_BASH", "1") == "0":
        return None
    if not engine_available(quick=True):  # nothing could be stored: don't wrap (SessionStart tells the user)
        return None
    tin = dict(payload.get("tool_input") or {})
    cmd = tin.get("command")
    if not isinstance(cmd, str) or not cmd.strip() or tin.get("run_in_background") or WRAP_MARK in cmd:
        return None
    sid = store.safe_session_id(payload.get("session_id") or "")
    call_id = re.sub(r"[^0-9A-Za-z_-]", "", payload.get("tool_use_id") or "") or f"pre{os.getpid()}"
    out = store.home() / f".out-{sid[:8]}-{call_id}"
    try:
        Path(str(out) + ".cmd").write_text(cmd)
    except OSError:
        pass
    gist_cmd = " ".join(shlex.quote(x) for x in (sys.executable, os.path.abspath(__file__), "--emit", str(out), sid, call_id))
    q_out = shlex.quote(str(out))
    finish = f"{{ {gist_cmd} || cat {q_out}; rm -f {q_out} {shlex.quote(str(out) + '.cmd')}; }}"
    # An `exit` inside the user's command would end the shell before the output is printed (the model would see
    # nothing). The EXIT trap prints it to the original stdout (saved on fd 198) in that case; it is removed on the
    # normal path, so cd/export behave exactly as before.
    tin["command"] = (
        f"exec 198>&1 199>&2; trap '__nc_rc=$?; {finish.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))} >&198 2>&199; exit $__nc_rc' EXIT\n"
        f"{{ {WRAP_MARK}\n{cmd}\n}} > {q_out} 2>&1; __nc_rc=$?; trap - EXIT; exec 198>&- 199>&-; "
        f"{finish}; (exit $__nc_rc)"
    )
    # No permissionDecision: the normal permission flow still decides whether the command may run.
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": tin}}


def emit(out_path: str, session_id: str, call_id: str) -> int:
    """Called by the wrapped command: print the output itself if small, otherwise store it and print the gist."""
    with open(out_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    command = None
    try:
        command = Path(out_path + ".cmd").read_text()
    except OSError:
        pass
    try:
        replacement = shrink(session_id, "Bash", text, call_id, json.dumps({"command": command or ""}), command)
    except Exception:
        replacement = None
    if replacement is not None and not replacement.endswith("\n"):
        replacement += "\n"
    sys.stdout.write(replacement if replacement is not None else text)
    return 0


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DELEGATE = (PLUGIN_ROOT / "agents" / "investigator.md").exists()
DELEGATE_NOTE = (
    "Context budget note from the Nutcracker plugin: when you need specific facts from large command output "
    "(logs, test runs, lint reports, data dumps), delegate the digging to the `nutcracker:investigator` subagent "
    "(Task tool, subagent_type 'nutcracker:investigator'; it runs on a cheaper model). Give it the exact question and "
    "the command or the nc:... ref; it returns only the answer and evidence. Do the code changes yourself."
)


def engine_available(quick: bool = False) -> bool:
    """quick: only check the engine can be found (cheap, runs before every Bash call); else really import it."""
    try:
        if quick:
            import importlib.util

            return importlib.util.find_spec("nutcracker_ai") is not None
        import nutcracker_ai  # noqa: F401

        return True
    except Exception:
        return False


SETUP_NOTE = (
    "Nutcracker plugin: the engine (nutcracker_ai) is not installed for {python}, so large outputs are NOT being "
    "summarized. One-time fix: run /nutcracker:setup, or in a terminal: python3 \"{setup}\""
)


def session_start(payload: dict) -> dict | None:
    store.prune(store.env_int("NUTCRACKER_RETENTION_DAYS", 7))
    result: dict = {}
    if not engine_available():
        # systemMessage is shown to the user only; it costs no model tokens.
        result["systemMessage"] = SETUP_NOTE.format(python=sys.executable, setup=PLUGIN_ROOT / "scripts" / "setup.py")
    elif DELEGATE:
        result["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": DELEGATE_NOTE}
    return result or None


def main() -> int:
    if os.environ.get("NUTCRACKER_DISABLE") == "1":
        if len(sys.argv) > 1 and sys.argv[1] == "--emit":  # wrapped command still has to print its output
            sys.stdout.write(open(sys.argv[2], encoding="utf-8", errors="replace").read())
        return 0
    if len(sys.argv) == 5 and sys.argv[1] == "--emit":
        return emit(sys.argv[2], sys.argv[3], sys.argv[4])
    try:
        payload = json.load(sys.stdin)
        event = payload.get("hook_event_name")
        if event == "PostToolUse":
            result = post_tool_use(payload)
        elif event == "PreToolUse":
            result = pre_tool_use(payload)
        elif event == "SessionStart":
            result = session_start(payload)
        else:
            result = None
        if result:
            sys.stdout.write(json.dumps(result, ensure_ascii=False))
    except Exception as exc:  # fail open: original output is kept
        if os.environ.get("NUTCRACKER_DEBUG") == "1":
            print(f"nutcracker hook error: {exc!r}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
