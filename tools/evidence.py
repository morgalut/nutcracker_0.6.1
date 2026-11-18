#!/usr/bin/env python3
"""Generate docs/evidence/EVIDENCE.md from the raw A/B data in nutcracker-claude-code/ab_results/.

Every number in the feasibility report and the decks must come from this file, never typed by hand.
  python tools/evidence.py           regenerate
  python tools/evidence.py --check   fail if the committed file is out of date (CI, build.sh)
Standard library only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "nutcracker-claude-code" / "ab_results"
OUT = ROOT / "docs" / "evidence" / "EVIDENCE.md"


def load(run: str) -> dict | None:
    p = RESULTS / run / "summary.json"
    return json.loads(p.read_text()) if p.exists() else None


def rows(run: str) -> list[dict]:
    p = RESULTS / run / "results.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def pct(x: float) -> str:
    return f"{x:+.1f}%"


def ci(c) -> str:
    return f"{c[0]:+.1f}% … {c[1]:+.1f}%" if c else "–"


def ab_table() -> list[str]:
    out = ["| run | date | plugin | model | suite | pairs | cost change | 95% CI | success A / B | verdict |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for d in sorted(p for p in RESULTS.iterdir() if (p / "summary.json").exists()):
        s = json.loads((d / "summary.json").read_text())
        if not s.get("pairs"):
            continue  # single-arm calibration pilots: listed in quality_table()
        m, c = s["meta"], s["metrics"]["cost_usd"]
        label = m.get("pair") or ""
        out.append(
            f"| `{d.name}`{' ' + label if label else ''} | {str(m.get('started', ''))[:10]} | {m.get('plugin_version', '?')} "
            f"| {m.get('model', '?')} | {m.get('suite') or 'basic'} | {s['pairs']} | {pct(c['change_pct'])} | {ci(c.get('pct_ci95'))} "
            f"| {s['success']['A']} / {s['success']['B']} | **{s['verdict']}** |")
    return out


def loop_table() -> list[str]:
    out = ["| run | arm | sessions | success | mean cost (USD) | mean turns | budget |",
           "|---|---|---|---|---|---|---|"]
    for d in sorted(RESULTS.glob("loop_*")):
        meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
        rs = [r for r in rows(d.name) if r.get("valid", True)]
        for arm in sorted({r["arm"] for r in rs}):
            a = [r for r in rs if r["arm"] == arm]
            out.append(f"| `{d.name}` | {arm} | {len(a)} | {sum(bool(r['success']) for r in a)}/{len(a)} "
                       f"| {mean(r['cost_usd'] for r in a):.4f} | {mean(r['turns'] for r in a):.1f} | {meta.get('budget', '–')} |")
    return out


def quality_table() -> list[str]:
    out = ["| run | max turns | pairs | success A → B | only B / only A solved | exact McNemar p | verdict | turns A → B |",
           "|---|---|---|---|---|---|---|---|"]
    for d in sorted(RESULTS.glob("quality_*")):
        if (d / "quality.json").exists():
            q = json.loads((d / "quality.json").read_text())
            for name, a in [("all", q["all"])] + [(t, v) for t, v in q["tasks"].items()]:
                out.append(f"| `{d.name}`{'' if name == 'all' else ' · ' + name} | {q['max_turns']} | {a['pairs']} "
                           f"| {a['success_A']} → {a['success_B']} | {a['only_B']} / {a['only_A']} | {a['p']} "
                           f"| {'**' + a['verdict'] + '**' if name == 'all' else a['verdict']} | {a['turns_A']:.1f} → {a['turns_B']:.1f} |")
    out += ["", "Baseline-only calibration pilots (arm A, never saw the plugin):", "",
            "| run | max turns | baseline success |", "|---|---|---|"]
    for d in sorted(RESULTS.glob("quality_pilot*")):
        meta = json.loads((d / "meta.json").read_text())
        rs = rows(d.name)
        out.append(f"| `{d.name}` | {meta.get('max_turns')} | {sum(bool(r['success']) for r in rs)}/{len(rs)} |")
    return out


def levers() -> list[str]:
    out = ["| lever | measured effect | how it was computed |", "|---|---|---|"]
    son, hai = load("v05_sonnet_merged"), load("v05_haiku_merged")
    if son and hai:
        sc, hc = son["metrics"]["cost_usd"]["A_total"], hai["metrics"]["cost_usd"]["A_total"]
        out.append(f"| Route routine work to Haiku | **{sc / hc:.1f}× cheaper** (${sc:.3f} → ${hc:.3f}); success "
                   f"{son['success']['A']}/{son['pairs']} vs {hai['success']['A']}/{hai['pairs']} "
                   "| arm A (no plugin) of `v05_sonnet_merged` vs `v05_haiku_merged`: same 9 tasks, same seeds |")
    for model, long_run, basic_run in (("Sonnet", "cc_long_sonnet", "v05_sonnet_basic"), ("Haiku", "cc_long_haiku", "v05_haiku_basic")):
        lr, br = [r for r in rows(long_run) if r.get("arm") == "A" and r.get("valid")], \
                 [r for r in rows(basic_run) if r.get("arm") == "A" and r.get("valid")]
        if lr and br:
            one = mean(r["cost_usd"] for r in lr)
            reps = sorted({r["rep"] for r in br})
            five = mean(sum(r["cost_usd"] for r in br if r["rep"] == k) for k in reps)
            out.append(f"| Batch 5 related jobs in one session ({model}) | **{pct((one / five - 1) * 100)}** "
                       f"(${five:.4f} → ${one:.4f} per 5 jobs) | arm A: `{long_run}` (1 session, n={len(lr)}) vs "
                       f"`{basic_run}` (5 sessions per rep, n={len(reps)}); different seeds |")
    base = [r for r in rows("loop_haiku_long_b8k") if r["arm"] == "A" and r.get("valid", True)]
    for run, label in (("loop_haiku_long_b8k", "engine 0.4.0"), ("loop_haiku_long_b8k_v05", "engine + outcome placeholders")):
        b = [r for r in rows(run) if r["arm"] == "B" and r.get("valid", True)]
        if base and b:
            ca, cb = sum(r["cost_usd"] for r in base), sum(r["cost_usd"] for r in b)
            ta, tb = mean(r["turns"] for r in base), mean(r["turns"] for r in b)
            out.append(f"| Force an 8k-token context budget ({label}) | **{pct((cb / ca - 1) * 100)}** cost, turns "
                       f"{ta:.1f} → {tb:.1f}, success {sum(r['success'] for r in b)}/{len(b)} | agent loop, Haiku, "
                       f"`{run}` arm B vs `loop_haiku_long_b8k` arm A (no clearing), totals over {len(b)} sessions |")
    v = load("v05_sonnet_merged")
    if v:
        c = v["metrics"]["cost_usd"]
        out.append(f"| Plugin output gists (Sonnet, v0.5) | **{pct(c['change_pct'])}** (CI {ci(c['pct_ci95'])}) "
                   f"| pre-registered paired A/B `v05_sonnet_merged`, {v['pairs']} pairs |")
    for name, label, kind in (
            ("v07_huge_haiku/pair_BC", "Fix for output > 1 MiB: plugin 0.6.1 → 0.7.0 (Haiku)", "pre-registered primary"),
            ("v07_huge_haiku/pair_AC", "Plugin 0.7.0 vs no plugin, output > 1 MiB (Haiku)", "pre-registered secondary"),
            ("v07_huge_haiku", "Plugin 0.6.1 vs no plugin, output > 1 MiB (Haiku)", "exploratory, not pre-registered")):
        s = load(name)
        if s:
            c = s["metrics"]["cost_usd"]
            out.append(f"| {label} | **{pct(c['change_pct'])}** (CI {ci(c['pct_ci95'])}); success "
                       f"{s['success']['A']}/{s['pairs']} → {s['success']['B']}/{s['pairs']}; verdict {s['verdict']} "
                       f"| {kind} (`ab/PREREG_V07.md`), `{name}` |")
    return out


def render() -> str:
    # merged runs (and paired views) repeat sessions from other runs: count each session once
    seen = {}
    for d in RESULTS.iterdir():
        if d.is_dir():
            for r in rows(d.name):
                key = (r.get("task"), r.get("rep"), r.get("arm"), r.get("seed"), r.get("cost_usd"), r.get("turns"),
                       r.get("all_input_tokens"))
                seen[key] = r.get("cost_usd") or 0
    total_sessions, total_cost = len(seen), sum(seen.values())
    parts = [
        "# Evidence index",
        "",
        "Generated by `python tools/evidence.py` from `nutcracker-claude-code/ab_results/`. Do not edit by hand;",
        "`build.sh` and CI fail when this file is out of date.",
        "",
        f"**{total_sessions} recorded sessions, ${total_cost:.2f} provider-reported spend** across all runs below.",
        "Success is always checked by a script against the files the agent left, never by the model's own claim.",
        "",
        "## Headline levers",
        "",
        *levers(),
        "",
        "## Every A/B run in real Claude Code sessions",
        "",
        "A = without the plugin (or the first arm named in the run), B = with it. Verdict rule fixed before data",
        "(`ab/report.py`): PASS = cost CI entirely below 0 and success non-inferior with ≥ 10 pairs.",
        "",
        *ab_table(),
        "",
        "## Does it make Claude more correct? (`ab/PREREG_QUALITY.md`, rule in `ab/quality.py`)",
        "",
        "Paired success, Haiku, plugin 0.7.0. BETTER/WORSE need exact McNemar p < 0.05; per-task rows are not",
        "corrected for multiple comparisons. The turn limit is the stress variable: with enough turns both arms are at 100%.",
        "",
        *quality_table(),
        "",
        "## Engine in its own agent loop (`ab/agentloop.py`)",
        "",
        "A = Claude Code-like loop, B = engine manages the message list, C = engine + gist. Costs from provider usage.",
        "",
        *loop_table(),
        "",
    ]
    return "\n".join(parts)


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text() != text:
            print("docs/evidence/EVIDENCE.md is out of date: run python tools/evidence.py")
            return 1
        print("evidence up to date")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
