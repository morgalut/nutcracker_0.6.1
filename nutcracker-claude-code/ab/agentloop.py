#!/usr/bin/env python3
"""Nutcracker in its native setting: YOUR OWN agent loop (you own the message list), not Claude Code.

Same tasks and checkers as the Claude Code A/B. One minimal agent: a `bash` tool run in the task dir.

  A  claude-code-like baseline: full history; output over 30,000 chars is saved to a file and the model
     sees a 2 KB preview + the path (what Claude Code 2.1.x does). Incremental prompt caching (best practice).
  B  Nutcracker engine: every request is built from `ctx.build()` under a token budget; old tool results are
     cleared to a placeholder (sticky, cache-friendly) and can be brought back with `restore_context`.
  C  B + the plugin's gist: output >= GIST_MIN_TOKENS (and not a file display / code) arrives as a gist with
     a ref; `restore_context` returns line ranges or regex matches of the full text.

Costs are computed from provider usage with per-token prices fitted exactly (0.00% error) to Claude Code's own
cost reports for the same models.

    python -m ab.agentloop --model claude-haiku-5-5 --suite basic --reps 2 --arms A,B,C --out ab_runs/loop_haiku
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "scripts"))

import nc_store  # noqa: E402
from ab.tasks import find_task, suites  # noqa: E402

PRICES = {  # $/token: input, cache write (5 min), cache read, output - fitted to Claude Code cost reports
    "claude-sonnet-5-5": (2.0e-6, 2.5e-6, 0.1e-6, 10e-6),
    "claude-haiku-5-5": (0.1e-6, 0.125e-6, 0.01e-6, 0.5e-6),
}
PERSIST_CHARS, PREVIEW_CHARS = 30_000, 2_000
GIST_MIN_TOKENS = 4_000
SYSTEM = (
    "You are an autonomous coding agent. You have a `bash` tool that runs commands in the task's working directory "
    "(state such as `cd` does not persist between calls; use relative paths or `cd dir && ...`). Work efficiently. "
    "When the task is complete, reply with one short final line and no tool call."
)
NC_NOTE = (
    " To save context, older tool outputs may be replaced by a short placeholder, and large outputs may arrive as a "
    "gist. Use `restore_context` (id, optional start_line/end_line or pattern) to get exact lines back when you need them."
)
BASH_TOOL = {
    "name": "bash",
    "description": "Run a bash command in the task's working directory. Returns stdout+stderr and the exit code.",
    "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
}
RESTORE_NAME = "restore_context"  # the name the engine's own placeholders point to
RESTORE_TOOL = {
    "name": RESTORE_NAME,
    "description": (
        "Get back stored tool output that was cleared or summarized. `id` is the number in the placeholder or ref "
        "(e.g. 'stored as entry 42' or 'nc:...:42' -> 42). Optional: start_line/end_line for a range, or pattern "
        "(regex) to return only matching lines with line numbers. Output is capped at 20,000 chars."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"},
                       "pattern": {"type": "string"}},
        "required": ["id"],
    },
}
_print_lock = threading.Lock()


def run_bash(cmd: str, cwd: Path, spill: Path, n: int) -> str:
    try:
        p = subprocess.run(["bash", "-c", cmd], cwd=cwd, capture_output=True, text=True, timeout=180)
        out, rc = p.stdout + (("\n" if p.stdout and p.stderr else "") + p.stderr if p.stderr else ""), p.returncode
    except subprocess.TimeoutExpired:
        out, rc = "[timed out after 180 s]", 124
    return out + (f"\n[exit code {rc}]" if rc else "")


def persisted(text: str, spill: Path, n: int) -> str:
    """Claude Code 2.1.x behaviour for big output: save to a file, show a 2 KB preview."""
    if len(text) <= PERSIST_CHARS:
        return text
    f = spill / f"tool-output-{n}.txt"
    f.write_text(text)
    return (f"<persisted-output>\nOutput too large ({len(text) / 1024:.1f}KB). Full output saved to: {f}\n\n"
            f"Preview (first 2KB):\n{text[:PREVIEW_CHARS]}\n</persisted-output>")


DISPLAY = re.compile(r"(^|[;&|]\s*)(cat|head|sed\s+-n|nl|less|more|diff|git\s+(diff|show))\b")


def slice_text(text: str, args: dict) -> str:
    lines = text.splitlines()
    if args.get("pattern"):
        try:
            rx = re.compile(args["pattern"], re.I)
        except re.error as e:
            return f"error: bad pattern: {e}"
        hits = [f"{i}: {l}" for i, l in enumerate(lines, 1) if rx.search(l)]
        body = "\n".join(hits[:200]) or "no matches"
        return body[:20_000]
    a = max(1, int(args.get("start_line") or 1))
    b = min(len(lines), int(args.get("end_line") or len(lines)))
    return "\n".join(f"{i}: {lines[i - 1]}" for i in range(a, b + 1))[:20_000]


def call_api(client, **kw):
    for attempt in range(6):
        try:
            return client.messages.create(**kw)
        except Exception as e:  # rate limits / overload: back off and retry
            if attempt == 5 or not any(s in str(e).lower() for s in ("overload", "rate", "529", "500", "timeout", "connection")):
                raise
            time.sleep(5 * (attempt + 1))


def run(task_name: str, seed: int, arm: str, a) -> dict:
    import anthropic
    from nutcracker_ai import ClearToolResults, NutCracker

    task = find_task(task_name)
    work = Path(tempfile.mkdtemp(prefix=f"loop_{task_name}_{arm}_"))
    spill = Path(tempfile.mkdtemp(prefix="spill_"))
    secret = task.setup(work, seed) or {}
    client = anthropic.Anthropic(max_retries=3)
    prompt = task.prompt + "\n\nWork only inside the current directory. Do not ask questions; finish on your own."
    use_nc = arm in ("B", "C")
    tools = [BASH_TOOL] + ([RESTORE_TOOL] if use_nc else [])
    usage = {"input": 0, "write": 0, "read": 0, "output": 0}
    calls, peak, restores, gists, cleared_max, n_tool = 0, 0, 0, 0, 0, 0
    full_text: dict[int, str] = {}  # C: entry id -> full output behind a gist
    error = None

    if use_nc:
        ctx = NutCracker(model=a.model, max_input_tokens=a.budget, keep_recent=4, wrap_label="data",
                         trusted_tools={"bash", RESTORE_NAME},
                         clear_tool_results=ClearToolResults(keep_last=a.keep_last, clear_at_least_tokens=1500,
                                                             clear_inputs=bool(a.clear_inputs), **({"outcome_chars": a.outcome_chars} if a.outcome_chars else {})))
        ctx.system(SYSTEM + NC_NOTE)
        ctx.user(prompt, pinned=True)
    else:
        messages = [{"role": "user", "content": [{"type": "text", "text": prompt}]}]

    try:
        for turn in range(a.max_turns):
            if use_nc:
                view = ctx.build()
                cleared_max = max(cleared_max, sum(1 for it in view.items if it.state == "cleared"))
                req = ctx.request(view)
                # incremental cache marker on the newest block too (engine marks system + stable prefix)
                last = req["messages"][-1]["content"][-1]
                if sum(1 for m in req["messages"] for b in m["content"] if "cache_control" in b) < 3:
                    last["cache_control"] = {"type": "ephemeral"}
                kw = dict(system=req.get("system"), messages=req["messages"])
            else:
                for m in messages:
                    for b in m["content"]:
                        b.pop("cache_control", None)
                messages[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
                kw = dict(system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}], messages=messages)
            resp = call_api(client, model=a.model, max_tokens=4096, tools=tools, **kw)
            u = resp.usage
            calls += 1
            usage["input"] += u.input_tokens or 0
            usage["write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
            usage["read"] += getattr(u, "cache_read_input_tokens", 0) or 0
            usage["output"] += u.output_tokens or 0
            peak = max(peak, (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0))
            uses = [b for b in resp.content if b.type == "tool_use"]
            if use_nc:
                for b in resp.content:
                    if b.type == "text" and b.text.strip():
                        ctx.assistant(b.text)
                    elif b.type == "tool_use":
                        ctx.tool_call(b.id, b.name, json.dumps(b.input))
            else:
                messages.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content
                                                                  if b.type in ("text", "tool_use") and (b.type != "text" or b.text.strip())]})
            if not uses:
                break
            results = []
            for b in uses:
                n_tool += 1
                if b.name == RESTORE_NAME and use_nc:
                    restores += 1
                    i = int(b.input.get("id", -1))
                    if i in full_text:
                        out = slice_text(full_text[i], b.input)
                    else:
                        raw = ctx.run_restore_tool({"id": i}, max_chars=200_000)
                        out = slice_text(raw, b.input) if (b.input.get("pattern") or b.input.get("start_line")) else raw[:20_000]
                else:
                    cmd = str(b.input.get("command", ""))
                    raw = run_bash(cmd, work, spill, n_tool)
                    out = persisted(raw, spill, n_tool)
                    if arm == "C" and len(raw) // 4 >= GIST_MIN_TOKENS and not DISPLAY.search(cmd):
                        nxt = ctx.entries()[-1].id + 1  # ids are sequential: the id this tool_result will get
                        g = nc_store.gist(raw, head=15, tail=20, signals=12)
                        gtxt = (f"[nutcracker] output was ~{len(raw) // 4:,} tokens ({raw.count(chr(10)) + 1:,} lines). GIST below; "
                                f"lines in the middle are NOT shown. Full output: {RESTORE_NAME}(id={nxt}, pattern=... or "
                                f"start_line/end_line).\n{g}")
                        if len(gtxt) < len(out):
                            out = gtxt
                            gists += 1
                            full_text[nxt] = raw
                if use_nc:
                    eid = ctx.tool_result(b.id, b.name, out)
                    if full_text and max(full_text) == eid + 1:  # defensive: id prediction was off by one
                        full_text[eid] = full_text.pop(eid + 1)
                else:
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            if not use_nc:
                messages.append({"role": "user", "content": results})
    except Exception as e:
        error = f"{type(e).__name__}: {str(e)[:300]}"

    ok, detail = (False, f"api error: {error}") if error else task.check(work, secret)
    p = PRICES.get(a.model, PRICES["claude-sonnet-5-5"])
    cost = usage["input"] * p[0] + usage["write"] * p[1] + usage["read"] * p[2] + usage["output"] * p[3]
    row = {"task": task_name, "rep": seed, "arm": arm, "valid": error is None, "invalid_reason": error, "success": ok,
           "check_detail": detail[:500], "cost_usd": cost, "all_input_tokens": usage["input"] + usage["write"] + usage["read"],
           "input_tokens": usage["input"], "cache_creation_tokens": usage["write"], "cache_read_tokens": usage["read"],
           "output_tokens": usage["output"], "peak_context": peak, "turns": calls, "tool_calls": n_tool,
           "nutcracker_tool_calls": restores, "shrunk_results": gists, "cleared_max": cleared_max}
    with _print_lock:
        print(f"[{arm}] {task_name:14s} seed {seed}  {'ok ' if ok else 'FAIL'}  ${cost:.4f}  in={row['all_input_tokens']:>9,}  "
              f"peak={peak:>7,}  turns={calls}  restores={restores}  gists={gists}  cleared<= {cleared_max}"
              f"{'  ERROR ' + error if error else ''}", flush=True)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(spill, ignore_errors=True)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--suite", default="basic", choices=sorted(suites()))
    ap.add_argument("--tasks", default=None)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--first-rep", type=int, default=0)
    ap.add_argument("--arms", default="A,B,C")
    ap.add_argument("--budget", type=int, default=20_000, help="Nutcracker max_input_tokens for arms B/C")
    ap.add_argument("--keep-last", type=int, default=2, help="newest tool results always kept in full (B/C)")
    ap.add_argument("--clear-inputs", type=int, default=1, help="1 = also clear the arguments of cleared calls (engine default)")
    ap.add_argument("--outcome-chars", type=int, default=0, help="engine 0.5: placeholder says how a cleared result ended")
    ap.add_argument("--max-turns", type=int, default=60)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    suite = suites()[a.suite]
    tasks = [t for t in (a.tasks or ",".join(suite)).split(",") if t]
    arms = a.arms.split(",")
    plan = [(t, 1000 * r + 17, arm) for r in range(a.first_rep, a.first_rep + a.reps) for t in tasks for arm in arms]
    a.out.mkdir(parents=True, exist_ok=True)
    print(f"{len(plan)} agent runs: model={a.model} suite={a.suite} arms={arms} budget={a.budget} keep_last={a.keep_last}")
    with ThreadPoolExecutor(a.jobs) as ex:
        rows = list(ex.map(lambda p: run(p[0], p[1], p[2], a), plan))
    with open(a.out / "results.jsonl", "a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    (a.out / "meta.json").write_text(json.dumps({"model": a.model, "suite": a.suite, "reps": a.reps, "tasks": tasks, "arms": arms,
                                                 "budget": a.budget, "keep_last": a.keep_last, "clear_inputs": a.clear_inputs, "outcome_chars": a.outcome_chars, "claude_version": "agent loop (no Claude Code)",
                                                 "plugin_version": "engine 0.4.0 + gist 0.5.0"}, indent=2))
    tot = {arm: sum(r["cost_usd"] for r in rows if r["arm"] == arm) for arm in arms}
    ok = {arm: sum(r["success"] for r in rows if r["arm"] == arm) for arm in arms}
    n = len(plan) // len(arms)
    print("\n" + "  ".join(f"{arm}: ${tot[arm]:.4f} ok {ok[arm]}/{n}" for arm in arms))
    return 0


if __name__ == "__main__":
    sys.exit(main())
