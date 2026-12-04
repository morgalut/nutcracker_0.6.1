"""Aggregate results.jsonl into a paired A/B report (Markdown + JSON) with a pre-stated verdict rule.

Pairs: the same task and seed run once without the plugin (A) and once with it (B).
Verdict (stated before any data):
  PASS          valid pairs >= MIN_PAIRS, cost change 95% CI entirely below 0, and B loses at most
                NONINF_MARGIN more pairs than it wins on task success (non-inferiority)
  FAIL          the CI is entirely above 0, or B loses more than NONINF_MARGIN extra pairs on success
  INCONCLUSIVE  anything else (too few pairs, CI crosses 0)
"""
from __future__ import annotations

import json
import sys
import random
import statistics
from collections import defaultdict
from pathlib import Path

MIN_PAIRS = 10
NONINF_MARGIN = 1
METRICS = [
    ("cost_usd", "cost (USD, provider-priced)"),
    ("all_input_tokens", "input tokens (incl. cache read/write)"),
    ("cache_read_tokens", "cache-read tokens"),
    ("output_tokens", "output tokens"),
    ("peak_context", "peak context per call"),
    ("turns", "turns"),
]


def load(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    latest = {}
    for r in rows:  # a resumed/re-run key replaces the earlier row
        latest[(r["task"], r["rep"], r["arm"])] = r
    return list(latest.values())


def valid(r: dict) -> bool:
    return r.get("valid", False)


def bootstrap_ci(diffs: list[float], n: int = 10000, seed: int = 0) -> tuple[float, float]:
    if len(diffs) < 2:
        return (float("nan"), float("nan"))
    rnd = random.Random(seed)
    means = sorted(statistics.fmean(rnd.choices(diffs, k=len(diffs))) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def pairs_of(rows: list[dict]) -> list[tuple[dict, dict]]:
    by = defaultdict(dict)
    for r in rows:
        by[(r["task"], r["rep"])][r["arm"]] = r
    return [(v["A"], v["B"]) for k, v in sorted(by.items()) if "A" in v and "B" in v and valid(v["A"]) and valid(v["B"])]


def summarize(rows: list[dict]) -> dict:
    pairs = pairs_of(rows)
    out = {"runs": len(rows), "invalid_runs": [r for r in rows if not valid(r)], "pairs": len(pairs), "metrics": {}, "tasks": {}}
    for key, _ in METRICS:
        a = [p[0].get(key) for p in pairs]
        b = [p[1].get(key) for p in pairs]
        if any(x is None for x in a + b) or not pairs:
            continue
        diffs = [y - x for x, y in zip(a, b)]
        sa, sb = sum(a), sum(b)
        lo, hi = bootstrap_ci(diffs)
        out["metrics"][key] = {
            "A_total": sa, "B_total": sb, "change_pct": (sb - sa) / sa * 100 if sa else None,
            "mean_diff": statistics.fmean(diffs), "ci95": [lo, hi],
            "pct_ci95": [lo / (sa / len(a)) * 100, hi / (sa / len(a)) * 100] if sa else None,
        }
    a_ok = sum(p[0]["success"] for p in pairs)
    b_ok = sum(p[1]["success"] for p in pairs)
    a_only = sum(p[0]["success"] and not p[1]["success"] for p in pairs)
    b_only = sum(p[1]["success"] and not p[0]["success"] for p in pairs)
    out["success"] = {"A": a_ok, "B": b_ok, "A_only": a_only, "B_only": b_only}
    for task in sorted({p[0]["task"] for p in pairs}):
        tp = [p for p in pairs if p[0]["task"] == task]
        ca, cb = sum(p[0]["cost_usd"] or 0 for p in tp), sum(p[1]["cost_usd"] or 0 for p in tp)
        ia, ib = sum(p[0]["all_input_tokens"] for p in tp), sum(p[1]["all_input_tokens"] for p in tp)
        out["tasks"][task] = {
            "pairs": len(tp), "A_ok": sum(p[0]["success"] for p in tp), "B_ok": sum(p[1]["success"] for p in tp),
            "cost_change_pct": (cb - ca) / ca * 100 if ca else None, "input_change_pct": (ib - ia) / ia * 100 if ia else None,
            "B_restore_calls": sum(p[1].get("nutcracker_tool_calls", 0) for p in tp),
            "B_shrunk": sum(p[1].get("shrunk_results", 0) for p in tp),
            "B_saved_chars": sum(p[1].get("hook_saved_chars", 0) for p in tp),
            "B_hook_events": sum(p[1].get("hook_events", 0) for p in tp),
            "B_deltas": sum(p[1].get("hook_deltas", 0) for p in tp),
            "A_agents": sum(sum((p[0].get("task_calls") or {}).values()) for p in tp),
            "B_agents": sum(sum((p[1].get("task_calls") or {}).values()) for p in tp),
            "A_turns": sum(p[0].get("turns") or 0 for p in tp), "B_turns": sum(p[1].get("turns") or 0 for p in tp),
        }
    b_runs = [r for r in rows if r["arm"] == "B" and valid(r)]
    out["hook_events"] = sum(r.get("hook_events", 0) for r in b_runs)
    out["replacements_seen"] = sum(r.get("shrunk_results", 0) for r in b_runs)
    cost = out["metrics"].get("cost_usd")
    ci = cost["ci95"] if cost else [float("nan")] * 2
    if len(pairs) < MIN_PAIRS:
        verdict = "INCONCLUSIVE"
        why = f"{len(pairs)} valid pairs < {MIN_PAIRS}"
    elif a_only - b_only > NONINF_MARGIN:
        verdict, why = "FAIL", f"B lost {a_only} pairs on success and won {b_only} (margin {NONINF_MARGIN})"
    elif ci[1] < 0:
        verdict, why = "PASS", "cost CI entirely below 0 and success non-inferior"
    elif ci[0] > 0:
        verdict, why = "FAIL", "cost CI entirely above 0 (the plugin costs more)"
    else:
        verdict, why = "INCONCLUSIVE", "cost CI crosses 0; add reps"
    out["verdict"], out["verdict_reason"] = verdict, why
    return out


def _f(x, pct=False):
    if x is None:
        return "–"
    if pct:
        return f"{x:+.1f}%"
    if isinstance(x, float) and abs(x) < 100:
        return f"{x:,.4f}"
    return f"{x:,.0f}"


def markdown(s: dict, meta: dict) -> str:
    L = ["# Nutcracker plugin: A/B in real Claude Code sessions", ""]
    if meta.get("pair"):
        L.append(f"**Comparison:** {meta['pair']}.")
    L.append(f"Model `{meta.get('model')}`, Claude Code `{meta.get('claude_version')}`, {meta.get('reps')} reps × {len(meta.get('tasks', []))} tasks, "
             f"plugin `{meta.get('plugin_version')}`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.")
    L += ["", f"## Verdict: **{s['verdict']}** — {s['verdict_reason']}", "",
          f"Valid pairs: {s['pairs']} · runs: {s['runs']} · invalid runs: {len(s['invalid_runs'])}", ""]
    sc = s.get("success", {})
    if s["pairs"]:
        L += ["## Task success", "", f"A {sc['A']}/{s['pairs']} · B {sc['B']}/{s['pairs']} · pairs only A solved: {sc['A_only']} · only B solved: {sc['B_only']}", ""]
    L += ["## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)", "",
          "| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |", "|---|---|---|---|---|---|---|"]
    for key, label in METRICS:
        x = s["metrics"].get(key)
        if not x:
            continue
        pc = x["pct_ci95"]
        L.append(f"| {label} | {_f(x['A_total'])} | {_f(x['B_total'])} | {_f(x['change_pct'], True)} | {_f(x['mean_diff'])} | "
                 f"[{_f(x['ci95'][0])}, {_f(x['ci95'][1])}] | {'[' + _f(pc[0], True) + ', ' + _f(pc[1], True) + ']' if pc else '–'} |")
    L += ["", "## Per task", "", "| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for t, x in s["tasks"].items():
        L.append(f"| {t} | {x['pairs']} | {x['A_ok']} | {x['B_ok']} | {_f(x['cost_change_pct'], True)} | {_f(x['input_change_pct'], True)} | "
                 f"{x.get('A_turns', 0)}→{x.get('B_turns', 0)} | {x.get('A_agents', 0)}/{x.get('B_agents', 0)} | "
                 f"{x['B_restore_calls']} | {x['B_shrunk']} ({x.get('B_deltas', 0)}) | {_f(x['B_saved_chars'])} |")
    if s.get("hook_events", 0) > s.get("replacements_seen", 0):
        L += ["", f"> **Warning:** the hook stored and replaced {s['hook_events']} outputs, but only {s['replacements_seen']} replacements "
              "appear in the transcripts. This Claude Code version may be ignoring `updatedToolOutput` for some tools; "
              "savings for those outputs are not real."]
    if s["invalid_runs"]:
        L += ["", "## Invalid runs (excluded)", ""]
        for r in s["invalid_runs"]:
            L.append(f"- {r['task']} rep {r['rep']} arm {r['arm']}: {r.get('invalid_reason')}")
    L += ["", "## How to read this", "",
          "- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.",
          "- `peak context per call` is the largest single request; it shows headroom, not cost.",
          "- Success is checked by a script against the files the agent left behind, never by the agent's own answer.",
          f"- Verdict rule (fixed in advance): PASS needs ≥{MIN_PAIRS} valid pairs, a cost CI entirely below 0 and at most {NONINF_MARGIN} net success loss."]
    return "\n".join(L) + "\n"


def write(results: Path, out_dir: Path, meta: dict) -> dict:
    s = summarize(load(results))
    (out_dir / "summary.json").write_text(json.dumps({"meta": meta, **s}, indent=2, default=str), encoding="utf-8")
    (out_dir / "report.md").write_text(markdown(s, meta), encoding="utf-8")
    return s


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Build report.md/summary.json from one or more run directories.")
    ap.add_argument("dirs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="where to write the merged report (default: the single dir)")
    ap.add_argument("--pair", default=None, help="compare two arms of a multi-arm run, e.g. A,C or B,C (second is shown as B)")
    a = ap.parse_args()
    out = a.out or a.dirs[0]
    out.mkdir(parents=True, exist_ok=True)
    metas = [json.loads((d / "meta.json").read_text(encoding="utf-8")) for d in a.dirs if (d / "meta.json").exists()]
    meta = dict(metas[0]) if metas else {}
    if len(a.dirs) > 1:
        meta["tasks"] = [t for m in metas for t in m.get("tasks", [])]
        meta["suite"] = "+".join(m.get("suite", "?") for m in metas)
        merged = out / "results.jsonl"
        merged.write_text("".join((d / "results.jsonl").read_text(encoding="utf-8") for d in a.dirs), encoding="utf-8")
        (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    src = out / "results.jsonl"
    if a.pair:
        x, y = [t.strip() for t in a.pair.split(",")]
        rows = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
        keep = []
        for r in rows:
            if r["arm"] in (x, y):
                r = dict(r, arm="A" if r["arm"] == x else "B")
                keep.append(json.dumps(r))
        out = out / f"pair_{x}{y}"
        out.mkdir(exist_ok=True)
        (out / "results.jsonl").write_text("\n".join(keep) + "\n", encoding="utf-8")
        meta = dict(meta, pair=f"{x} (shown as A) vs {y} (shown as B)")
        src = out / "results.jsonl"
    write(src, out, meta)
    text = (out / "report.md").read_text(encoding="utf-8")
    sys.stdout.buffer.write(text.encode("utf-8") + b"\n")  # the report has non-ASCII signs; Windows' console code page lacks them
