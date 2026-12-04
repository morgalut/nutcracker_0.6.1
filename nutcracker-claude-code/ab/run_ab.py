#!/usr/bin/env python3
"""Run the A/B: the same tasks in real `claude -p` sessions, without (A) and with (B) the Nutcracker plugin.

    python -m ab.run_ab --model sonnet --reps 3                 # 5 tasks x 3 reps x 2 arms = 30 sessions
    python -m ab.run_ab --dry-run                               # show the plan, run nothing
    python -m ab.run_ab --resume --out ab_runs/2026-11-14       # continue an interrupted run
    python -m ab.report ab_runs/2026-11-14                      # rebuild the report

Each session runs in a fresh copy of the task fixture (a temp dir), with tools restricted to
file and shell tools in that directory. Token usage is taken from Claude Code's own stream-json output.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_DIR = HERE.parent
sys.path.insert(0, str(PLUGIN_DIR))

from ab import report, streamparse  # noqa: E402
from ab.tasks import TASKS, find_task, prompt_for, suites  # noqa: E402

ALLOWED_TOOLS = ["Bash", "Read", "Edit", "MultiEdit", "Write", "Grep", "Glob", "Task", "mcp__plugin_nutcracker_nutcracker"]
# Variables that make a nested Claude Code think it is a child of the current one.
STRIP_ENV = ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_SKIP_PLUGIN_MCP_SERVERS",
             "CLAUDE_CODE_SKIP_PLUGIN_MCP_SERVERS_EXCEPT", "CLAUDE_CODE_ENTRYPOINT")
_lock = threading.Lock()


def launcher(binary: str) -> list[str]:
    """A .py stand-in for the CLI (tests) runs through this Python: Windows cannot execute a script by its shebang."""
    return [sys.executable, binary] if binary.endswith(".py") else [binary]


def claude_version(binary: str) -> str:
    try:
        return subprocess.run([*launcher(binary), "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception as e:
        return f"unknown ({e})"


def build_cmd(a, arm: str, prompt: str) -> list[str]:
    cmd = [*launcher(a.claude), "-p", prompt, "--output-format", "stream-json", "--verbose", "--max-turns", str(a.max_turns),
           "--permission-mode", a.permission_mode, "--allowedTools", ",".join(ALLOWED_TOOLS)]
    if a.model:
        cmd += ["--model", a.model]
    if a.max_budget_usd:
        cmd += ["--max-budget-usd", str(a.max_budget_usd)]
    if a.isolate:
        cmd += ["--setting-sources", "project,local"]  # ignore the user's own settings/plugins in BOTH arms
    if arm != "A":
        cmd += ["--plugin-dir", str(plugin_arms(a)[arm])]
    return cmd


def plugin_arms(a) -> dict:
    """B = --plugin-dir; extra arms (C, D, ...) = other plugin variants given with --arm C=/path."""
    arms = {"B": a.plugin_dir}
    for spec in a.arm or []:
        name, _, path = spec.partition("=")
        arms[name.strip()] = Path(path).resolve()
    return arms


_spent = {"usd": 0.0, "inflight": 0}
_budget_cv = threading.Condition(_lock)


def run_one(a, task_name: str, rep: int, arm: str, out_dir: Path) -> dict | None:
    with _budget_cv:
        # Wait while sessions in flight might still use their reserved worst case; skip only if the budget
        # cannot fit this session even when nothing else is running.
        while a.total_budget_usd and _spent["usd"] + a.max_budget_usd > a.total_budget_usd and _spent["inflight"] > 0:
            _budget_cv.wait()
        if a.total_budget_usd and _spent["usd"] + a.max_budget_usd > a.total_budget_usd:
            print(f"[{arm}] {task_name:14s} rep {rep}  SKIPPED: total budget ${a.total_budget_usd} would be exceeded "
                  f"(spent ${_spent['usd']:.2f} + cap ${a.max_budget_usd}); rerun with --resume and a higher budget", flush=True)
            return None
        _spent["usd"] += a.max_budget_usd  # reserve the worst case; corrected after the run
        _spent["inflight"] += 1
    task = find_task(task_name)
    seed = 1000 * rep + 17
    run_id = f"{task_name}__r{rep}__{arm}"
    work = Path(tempfile.mkdtemp(prefix=f"ab_{run_id}_"))
    nc_home = Path(tempfile.mkdtemp(prefix=f"nc_{run_id}_"))
    secret = task.setup(work, seed) or {}  # expected answers stay here, never in the agent's dir
    env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV}
    env.update(NUTCRACKER_HOME=str(nc_home), NUTCRACKER_PYTHON=a.nutcracker_python)
    if arm == "A":
        env["NUTCRACKER_DISABLE"] = "1"  # belt and braces, in case the plugin is installed globally
    cmd = build_cmd(a, arm, prompt_for(task))
    stream_path = out_dir / "streams" / f"{run_id}.jsonl"
    t0 = time.time()
    timed_out, rc, stderr = False, None, ""
    with open(stream_path, "w", encoding="utf-8") as fout:
        try:
            p = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=fout, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=a.timeout)
            rc, stderr = p.returncode, p.stderr[-2000:]
        except subprocess.TimeoutExpired as e:
            timed_out, stderr = True, (e.stderr or b"")[-2000:].decode(errors="replace") if isinstance(e.stderr, bytes) else str(e.stderr or "")
        except OSError as e:  # binary missing / not executable: record, don't crash the whole run
            stderr = f"could not start {a.claude}: {e}"
    wall = time.time() - t0
    m = streamparse.parse(stream_path.read_text(encoding="utf-8").splitlines())
    tot = streamparse.totals(m)
    sig = streamparse.plugin_signals(m)
    try:
        ok, detail = task.check(work, secret)
    except Exception as e:
        ok, detail = False, f"checker error: {e}"

    hook_rows = [json.loads(l) for f in nc_home.glob("claude-code/*.stats.jsonl") for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    mcp_rows = [json.loads(l) for f in nc_home.glob("claude-code/*.mcp.jsonl") for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]

    invalid = None
    if m["result"] is None:
        invalid = "no result message (crash/timeout/auth?)" + (f" stderr: {stderr.strip()[:300]}" if stderr.strip() else "")
    elif tot["is_error"] and not str(tot["subtype"]).startswith(("error_max_turns", "error_max_budget")):
        invalid = f"Claude Code error: {(m['result'].get('result') or '')[:200]}"
    elif arm == "A" and (sig["hook_fired"] or sig["tool_used"] or sig["server_connected"]):
        invalid = "baseline contaminated: Nutcracker was active in arm A"
    elif arm != "A" and not (sig["hook_fired"] or sig["server_listed"] or sig["tools_listed"] or sig["plugin_listed"]):
        invalid = "plugin not detected in arm B (check --plugin-dir and Claude Code >= 2.1.121)"
    row = {
        "task": task_name, "rep": rep, "arm": arm, "seed": seed, "success": ok, "check_detail": detail,
        "valid": invalid is None, "invalid_reason": invalid, "timed_out": timed_out, "returncode": rc, "wall_s": round(wall, 1),
        **tot, "peak_context": m["peak_context"], "api_calls": m["calls"], "tool_calls": m["tool_calls"],
        "nutcracker_tool_calls": m["nutcracker_tool_calls"], "shrunk_results": m["shrunk_results"],
        "task_calls": m["task_calls"], "subagent_api_calls": m["subagent_calls"], "subagent_tool_calls": m["subagent_tool_calls"],
        "tool_result_chars": m["tool_result_chars"], "plugin_signals": sig, "init": {k: m["init"].get(k) for k in ("model", "version")},
        "hook_events": len(hook_rows), "hook_deltas": sum(1 for r in hook_rows if r.get("kind") == "delta"), "hook_orig_chars": sum(r["orig_chars"] for r in hook_rows),
        "hook_saved_chars": sum(r["orig_chars"] - r["gist_chars"] for r in hook_rows),
        "mcp_calls": len(mcp_rows), "mcp_out_chars": sum(r["out_chars"] for r in mcp_rows), "stream": str(stream_path.name),
    }
    with _budget_cv:
        _spent["usd"] += (tot["cost_usd"] or 0) - a.max_budget_usd
        _spent["inflight"] -= 1
        _budget_cv.notify_all()
        with open(out_dir / "results.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        status = "ok " if ok else "FAIL"
        cost = f"${tot['cost_usd']:.4f}" if tot["cost_usd"] is not None else "$?"
        print(f"[{arm}] {task_name:14s} rep {rep}  {status}  {cost:>9}  in={tot['all_input_tokens']:>9,}  "
              f"turns={tot['turns']}  nc_calls={m['nutcracker_tool_calls']}  shrunk={m['shrunk_results']}"
              f"{'  INVALID: ' + invalid if invalid else ''}", flush=True)
    if not a.keep:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(nc_home, ignore_errors=True)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="sonnet", help="model alias or id passed to claude --model (default: sonnet)")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--first-rep", type=int, default=0, help="index of the first rep (seed = 1000*rep+17); use to keep pilot and confirmatory seeds apart")
    ap.add_argument("--suite", default="basic", choices=sorted(suites()), help="task suite (default: basic)")
    ap.add_argument("--tasks", default=None, help="comma-separated subset of the suite's tasks")
    ap.add_argument("--claude", default=shutil.which("claude") or "claude", help="path to the claude CLI")
    ap.add_argument("--plugin-dir", type=Path, default=PLUGIN_DIR)
    ap.add_argument("--arm", action="append", help="extra arm with another plugin variant, e.g. --arm C=/path/to/variant")
    ap.add_argument("--nutcracker-python", default=sys.executable, help="python that can import nutcracker_ai (for hook + MCP)")
    ap.add_argument("--max-turns", type=int, default=40)
    ap.add_argument("--timeout", type=int, default=900, help="seconds per session")
    ap.add_argument("--max-budget-usd", type=float, default=3.0, help="spending cap per session (0 = none)")
    ap.add_argument("--total-budget-usd", type=float, default=0.0, help="stop starting sessions once this total could be exceeded (0 = none)")
    ap.add_argument("--permission-mode", default="acceptEdits")
    ap.add_argument("--no-isolate", dest="isolate", action="store_false", help="do not pass --setting-sources project,local")
    ap.add_argument("--jobs", type=int, default=1, help="parallel sessions (watch your rate limits)")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--resume", action="store_true", help="skip (task, rep, arm) already in results.jsonl")
    ap.add_argument("--keep", action="store_true", help="keep fixture dirs for inspection")
    ap.add_argument("--only-arm", default=None, help="run a single arm (e.g. A for a baseline-difficulty pilot that never sees the plugin)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    _spent.update(usd=0.0, inflight=0)  # per run, never carried over between calls
    if a.total_budget_usd and a.max_budget_usd and a.total_budget_usd < a.max_budget_usd:
        ap.error(f"--total-budget-usd ({a.total_budget_usd}) is below the per-session cap --max-budget-usd "
                 f"({a.max_budget_usd}): no session could ever start. Raise the total or lower the cap.")

    if os.sep in a.claude and Path(a.claude).exists():
        a.claude = str(Path(a.claude).resolve())  # sessions run in another cwd
    a.plugin_dir = a.plugin_dir.resolve()
    suite = suites()[a.suite]
    tasks = [t.strip() for t in (a.tasks or ",".join(suite)).split(",") if t.strip()]
    unknown = [t for t in tasks if t not in suite]
    if unknown:
        ap.error(f"unknown tasks: {unknown}")
    plan = []
    for rep in range(a.first_rep, a.first_rep + a.reps):
        for i, t in enumerate(tasks):
            names = [a.only_arm] if a.only_arm else ["A", *plugin_arms(a)]
            k = (rep + i) % len(names)
            arms = names[k:] + names[:k]  # rotate the order against drift
            plan += [(t, rep, arm) for arm in arms]

    out = a.out or Path("ab_runs") / datetime.now().strftime("%Y%m%d-%H%M%S")
    print(f"{len(plan)} sessions: {len(tasks)} tasks x {a.reps} reps x {1 if a.only_arm else 1 + len(plugin_arms(a))} arms; model={a.model}; out={out}")
    if a.dry_run:
        print("example command (B):", " ".join(build_cmd(a, "B", "<prompt>")))
        for t, rep, arm in plan[:6]:
            print(f"  {t} rep {rep} arm {arm}")
        return 0
    try:
        subprocess.run([a.nutcracker_python, "-c", "import nutcracker_ai"], check=True, capture_output=True)
    except Exception:
        print(f"error: {a.nutcracker_python} cannot import nutcracker_ai; pass --nutcracker-python", file=sys.stderr)
        return 2

    (out / "streams").mkdir(parents=True, exist_ok=True)
    done = set()
    if a.resume and (out / "results.jsonl").exists():
        done = {(r["task"], r["rep"], r["arm"]) for r in report.load(out / "results.jsonl") if r.get("valid")}
    todo = [p for p in plan if p not in done]
    meta = {"model": a.model, "suite": a.suite, "reps": a.reps, "first_rep": a.first_rep, "tasks": tasks, "claude_version": claude_version(a.claude),
            "plugin_version": json.loads((a.plugin_dir / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version"),
            "arms": {k: str(v) for k, v in plugin_arms(a).items()},
            "max_turns": a.max_turns, "permission_mode": a.permission_mode, "isolate": a.isolate,
            "started": datetime.now().isoformat(timespec="seconds"), "verdict_rule": report.__doc__.strip()}
    if done and (out / "results.jsonl").exists():  # resumed runs count against the total budget too
        _spent["usd"] = sum(r.get("cost_usd") or 0 for r in report.load(out / "results.jsonl"))
    meta["total_budget_usd"] = a.total_budget_usd
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"Claude Code {meta['claude_version']}; {len(todo)} to run ({len(done)} already done)")

    if a.jobs > 1:
        with ThreadPoolExecutor(a.jobs) as ex:
            list(ex.map(lambda p: run_one(a, *p, out), todo))
    else:
        for p in todo:
            run_one(a, *p, out)
    s = report.write(out / "results.jsonl", out, meta)
    print(f"\nverdict: {s['verdict']} ({s['verdict_reason']})\nspent this run: ${_spent['usd']:.3f}\nreport: {out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
