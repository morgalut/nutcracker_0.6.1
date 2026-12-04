#!/usr/bin/env python3
"""Paired success analysis for the quality question (rule fixed in ab/PREREG_QUALITY.md before data).

    python -m ab.quality ab_results/quality_haiku_t4 [more run dirs...]

b = pairs only B solved, c = pairs only A solved; exact two-sided McNemar.
BETTER: b > c and p < 0.05. WORSE: c > b and p < 0.05. Otherwise NO DIFFERENCE SHOWN.
Writes <dir>/quality.md and <dir>/quality.json.
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from ab import report  # noqa: E402

ALPHA = 0.05


def mcnemar_exact(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def verdict(b: int, c: int) -> tuple[str, float]:
    p = mcnemar_exact(b, c)
    if b > c and p < ALPHA:
        return "BETTER", p
    if c > b and p < ALPHA:
        return "WORSE", p
    return "NO DIFFERENCE SHOWN", p


def analyse(run: Path) -> dict:
    rows = report.load(run / "results.jsonl")
    pairs = report.pairs_of(rows)
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}

    def block(ps):
        a = sum(x["success"] for x, _ in ps)
        bs = sum(y["success"] for _, y in ps)
        b = sum(1 for x, y in ps if y["success"] and not x["success"])
        c = sum(1 for x, y in ps if x["success"] and not y["success"])
        v, p = verdict(b, c)
        mean = lambda k, i: round(statistics.fmean(pr[i].get(k) or 0 for pr in ps), 5) if ps else None  # noqa: E731
        return {"pairs": len(ps), "success_A": a, "success_B": bs, "only_B": b, "only_A": c, "p": round(p, 4), "verdict": v,
                "cost_A": mean("cost_usd", 0), "cost_B": mean("cost_usd", 1), "turns_A": mean("turns", 0), "turns_B": mean("turns", 1),
                "gist_sessions_B": sum(1 for _, y in ps if (y.get("shrunk_results") or 0) > 0),
                "nc_tool_sessions_B": sum(1 for _, y in ps if (y.get("nutcracker_tool_calls") or 0) > 0)}

    by_task = defaultdict(list)
    for x, y in pairs:
        by_task[x["task"]].append((x, y))
    out = {"run": run.name, "model": meta.get("model"), "max_turns": meta.get("max_turns"), "claude_version": meta.get("claude_version"),
           "plugin_version": meta.get("plugin_version"), "all": block(pairs), "tasks": {t: block(ps) for t, ps in sorted(by_task.items())}}
    out["cost_verdict"] = report.summarize(rows).get("verdict") if pairs else None
    return out


def render(r: dict) -> str:
    a = r["all"]
    lines = [f"# Quality A/B: `{r['run']}`", "",
             f"Model {r['model']}, max turns {r['max_turns']}, {r['claude_version']}, plugin {r['plugin_version']}. "
             "Rule: `ab/PREREG_QUALITY.md`.", "",
             f"**Verdict: {a['verdict']}** — success A {a['success_A']}/{a['pairs']}, B {a['success_B']}/{a['pairs']}; "
             f"only B solved {a['only_B']}, only A solved {a['only_A']}; exact McNemar p = {a['p']}", "",
             "| task | pairs | success A | success B | only B | only A | p | verdict | turns A → B | cost A → B | B sessions with a gist |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, t in [("**all**", a)] + list(r["tasks"].items()):
        lines.append(f"| {name} | {t['pairs']} | {t['success_A']} | {t['success_B']} | {t['only_B']} | {t['only_A']} | {t['p']} | {t['verdict']} | "
                     f"{t['turns_A']} → {t['turns_B']} | ${t['cost_A']} → ${t['cost_B']} | {t['gist_sessions_B']} |")
    lines += ["", f"Cost verdict (`ab/report.py`, descriptive here): {r['cost_verdict']}"]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    for d in map(Path, argv or sys.argv[1:]):
        r = analyse(d)
        (d / "quality.json").write_text(json.dumps(r, indent=2))
        (d / "quality.md").write_text(render(r))
        print(render(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
