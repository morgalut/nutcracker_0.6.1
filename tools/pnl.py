#!/usr/bin/env python3
"""Profit-and-loss view of every paired session: does Nutcracker save money in EVERY session, or not?

    python tools/pnl.py            # write docs/investors/pnl.json and print a summary
    python tools/pnl.py --check    # exit 1 when pnl.json is out of date

A pair = the same task and seed run twice in real Claude Code sessions, once without and once with the lever.
Cost is what the provider reported for that session. "Cheaper" means strictly cheaper. Nothing is modelled or
extrapolated here: every number is a sum or count over recorded sessions in nutcracker-claude-code/ab_results/.

Tiers, from most to least reliable:
  confirmatory  rules written before the data (ab/PREREG_*.md), current product design, no artificial turn limit
  exploratory   everything else that was paired (earlier designs, pilots, turn-limited stress tests)
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "nutcracker-claude-code" / "ab_results"
OUT = ROOT / "docs" / "investors" / "pnl.json"
sys.path.insert(0, str(ROOT / "nutcracker-claude-code"))
from ab import report  # noqa: E402

# (label, run, arm without, arm with, lever, model, tier, note)
GROUPS = [
    ("Plugin gists · Sonnet · basic", "v05_sonnet_basic", "A", "B", "plugin", "sonnet", "confirmatory", "PREREG_V05"),
    ("Plugin gists · Sonnet · hard", "v05_sonnet_hard", "A", "B", "plugin", "sonnet", "confirmatory", "PREREG_V05"),
    ("Plugin gists · Haiku · basic", "v05_haiku_basic", "A", "B", "plugin", "haiku", "confirmatory", "PREREG_V05"),
    ("Plugin gists · Haiku · hard", "v05_haiku_hard", "A", "B", "plugin", "haiku", "confirmatory", "PREREG_V05"),
    ("Plugin 0.7.0 · Haiku · output > 1 MiB", "v07_huge_haiku", "A", "C", "plugin", "haiku", "confirmatory", "PREREG_V07 secondary"),
    ("Plugin 0.7.0 · Haiku · decoy tasks", "quality_haiku_t40", "A", "B", "plugin", "haiku", "confirmatory", "PREREG_QUALITY secondary"),
    ("v0.2 pilot · Sonnet", "pilot", "A", "B", "plugin", "sonnet", "exploratory", "earlier design"),
    ("v0.3 · Sonnet", "full_v030", "A", "B", "plugin", "sonnet", "exploratory", "earlier design"),
    ("v0.4 · Sonnet · hard pilot", "hard_pilot", "A", "B", "plugin", "sonnet", "exploratory", "earlier design"),
    ("v0.4 · Sonnet · hard", "hard_confirm", "A", "B", "plugin", "sonnet", "exploratory", "earlier design"),
    ("v0.4 · Haiku · basic", "haiku_confirm_basic", "A", "B", "plugin", "haiku", "exploratory", "earlier design"),
    ("v0.4 · Haiku · hard", "haiku_confirm_hard", "A", "B", "plugin", "haiku", "exploratory", "earlier design"),
    ("v0.4 · Haiku · explore", "explore_haiku_basic", "A", "B", "plugin", "haiku", "exploratory", "earlier design"),
    ("v0.4 · Haiku · explore hard", "explore_haiku_hard", "A", "B", "plugin", "haiku", "exploratory", "earlier design"),
    ("Investigator subagent · Sonnet", "agents_basic", "A", "B", "plugin", "sonnet", "exploratory", "rejected variant"),
    ("Investigator subagent · Sonnet · hard", "agents_hard", "A", "B", "plugin", "sonnet", "exploratory", "rejected variant"),
    ("Plugin · long sessions · Sonnet", "cc_long_sonnet", "A", "B", "plugin", "sonnet", "exploratory", "n = 3"),
    ("Plugin · long sessions · Haiku", "cc_long_haiku", "A", "B", "plugin", "haiku", "exploratory", "n = 3"),
    ("Plugin 0.6.1 · Haiku · output > 1 MiB", "v07_huge_haiku", "A", "B", "plugin", "haiku", "exploratory", "superseded version"),
    ("Plugin 0.7.0 · Haiku · 5-turn limit", "quality_haiku_t5", "A", "B", "plugin", "haiku", "exploratory", "artificial turn limit"),
    ("Plugin 0.7.0 · Haiku · 4-turn limit", "quality_haiku_t4", "A", "B", "plugin", "haiku", "exploratory", "artificial turn limit"),
]


def pairs(run: str, a: str, b: str) -> list[tuple[dict, dict]]:
    by = defaultdict(dict)
    for r in report.load(RESULTS / run / "results.jsonl"):
        by[(r["task"], r["rep"])][r["arm"]] = r
    out = []
    for key in sorted(by):
        v = by[key]
        if a in v and b in v and v[a].get("valid") and v[b].get("valid") and v[a].get("cost_usd") and v[b].get("cost_usd"):
            out.append((v[a], v[b]))
    return out


def routing_pairs() -> list[tuple[dict, dict]]:
    """Same task and seed, no plugin, Sonnet vs Haiku (the /nutcracker:quick lever)."""
    s = {(r["task"], r["rep"]): r for r in report.load(RESULTS / "v05_sonnet_merged" / "results.jsonl") if r["arm"] == "A" and r.get("valid")}
    h = {(r["task"], r["rep"]): r for r in report.load(RESULTS / "v05_haiku_merged" / "results.jsonl") if r["arm"] == "A" and r.get("valid")}
    return [(s[k], h[k]) for k in sorted(s) if k in h]


def summary(ps: list[tuple[dict, dict]]) -> dict:
    pct = [(y["cost_usd"] / x["cost_usd"] - 1) * 100 for x, y in ps]
    ta, tb = sum(x["cost_usd"] for x, _ in ps), sum(y["cost_usd"] for _, y in ps)
    return {
        "pairs": len(ps),
        "cheaper": sum(1 for x, y in ps if y["cost_usd"] < x["cost_usd"]),
        "dearer": sum(1 for x, y in ps if y["cost_usd"] > x["cost_usd"]),
        "cost_without": round(ta, 5), "cost_with": round(tb, 5), "net_change_pct": round((tb / ta - 1) * 100, 2),
        "median_change_pct": round(statistics.median(pct), 2), "best_pct": round(min(pct), 1), "worst_pct": round(max(pct), 1),
        "success_without": sum(bool(x["success"]) for x, _ in ps), "success_with": sum(bool(y["success"]) for _, y in ps),
    }


def sessions(ps, label) -> list[dict]:
    return [{"group": label, "task": x["task"], "rep": x["rep"], "without": round(x["cost_usd"], 5), "with": round(y["cost_usd"], 5),
             "change_pct": round((y["cost_usd"] / x["cost_usd"] - 1) * 100, 1),
             "result": "cheaper" if y["cost_usd"] < x["cost_usd"] else "dearer" if y["cost_usd"] > x["cost_usd"] else "same", "ok_without": bool(x["success"]), "ok_with": bool(y["success"])}
            for x, y in ps]


def build() -> dict:
    groups, conf, sonnet, haiku, everything = [], [], [], [], []
    for label, run, a, b, lever, model, tier, note in GROUPS:
        ps = pairs(run, a, b)
        if not ps:
            continue
        groups.append({"label": label, "run": run, "arms": f"{a} vs {b}", "lever": lever, "model": model, "tier": tier, "note": note, **summary(ps)})
        if tier == "confirmatory":
            conf += sessions(ps, label)
            (sonnet if model == "sonnet" else haiku).extend(ps)
        if note != "superseded version":
            everything.extend(ps)
    rp = routing_pairs()
    conf_ps = sonnet + haiku
    return {
        "source": "nutcracker-claude-code/ab_results (provider-reported cost per session); generated by tools/pnl.py",
        "claude_code": "2.1.325",
        "plugin": {"confirmatory": summary(conf_ps), "sonnet": summary(sonnet), "haiku": summary(haiku), "all_paired": summary(everything)},
        "routing": {**summary(rp), "sessions": sessions(rp, "Routing Sonnet -> Haiku")},
        "groups": groups,
        "plugin_sessions": conf,
    }


def csvs(d: dict) -> dict[str, str]:
    """The same data as three flat CSV files (for spreadsheets and the investor page)."""
    import csv
    import io

    model = {g["label"]: g["model"] for g in d["groups"]}

    def table(fields, rows):
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(fields)
        w.writerows(rows)
        return buf.getvalue()

    sess = table(["group", "model", "task", "seed_rep", "cost_without_usd", "cost_with_usd", "change_pct", "result", "solved_without", "solved_with"],
                 [[s["group"], model[s["group"]], s["task"], s["rep"], s["without"], s["with"], s["change_pct"], s["result"],
                   int(s["ok_without"]), int(s["ok_with"])] for s in d["plugin_sessions"]])
    rout = table(["task", "seed_rep", "cost_sonnet_usd", "cost_haiku_usd", "change_pct", "result", "solved_sonnet", "solved_haiku"],
                 [[s["task"], s["rep"], s["without"], s["with"], s["change_pct"], s["result"],
                   int(s["ok_without"]), int(s["ok_with"])] for s in d["routing"]["sessions"]])
    grp = table(["group", "tier", "model", "run", "note", "pairs", "cheaper", "dearer", "cost_without_usd", "cost_with_usd", "net_change_pct", "median_change_pct", "solved_without", "solved_with"],
                [[g["label"], g["tier"], g["model"], g["run"], g["note"], g["pairs"], g["cheaper"], g["dearer"], g["cost_without"], g["cost_with"],
                  g["net_change_pct"], g["median_change_pct"], g["success_without"], g["success_with"]] for g in d["groups"]])
    return {"plugin_sessions.csv": sess, "routing_sessions.csv": rout, "all_groups.csv": grp}


def main(argv: list[str]) -> int:
    built = build()
    data = json.dumps(built, indent=1) + "\n"
    files = {OUT: data, **{OUT.parent / k: v for k, v in csvs(built).items()}}
    if "--check" in argv:
        ok = all(p.exists() and p.read_text() == t for p, t in files.items())
        print("pnl.json up to date" if ok else "docs/investors/ is out of date: run python tools/pnl.py", file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for p, t in files.items():
        p.write_text(t)
    d = json.loads(data)
    for k in ("confirmatory", "sonnet", "haiku", "all_paired"):
        s = d["plugin"][k]
        print(f"plugin {k:12s} {s['cheaper']}/{s['pairs']} cheaper, net {s['net_change_pct']:+.1f}%")
    r = d["routing"]
    print(f"routing      {r['cheaper']}/{r['pairs']} cheaper, net {r['net_change_pct']:+.1f}%")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
