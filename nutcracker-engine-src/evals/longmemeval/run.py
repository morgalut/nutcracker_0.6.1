"""Retrieval-stage evaluation of Nutcracker on LongMemEval-format data (no model calls).

For each question the full timestamped history is added to one engine, then the view is built at token budgets that
are fractions of the history. We measure what the paper calls memory recall, at the turn level: are the evidence turns
(`has_answer: true`) in the view? Plus, for knowledge-update questions, whether the stale value is shown unlabelled,
and for abstention questions, whether `report.focus.coverage` flags the missing evidence.

Arms (each adds one mechanism):
  recency       plain build()                                  (what 0.2/0.3 did by default)
  focus         build(task=question)                           (0.3 relevance ranking)
  focus_time    + time_range from timeparse.range_for(question, question_date)
  focus_keys    + search keys from an extractor                (paper: K = V + fact)
  full          focus + time + keys + version keys             (paper: knowledge updates)

Keys: `--keys simulated` uses the generator's `_facts` (synthetic data only) with a recall and a noise rate;
`--keys rules` uses the offline rules extractor; `--keys FILE.jsonl` reads {"question_id", "session": i, "turn": j,
"keys": [...], "version_key": ...} rows produced by a real model (see extractors.py) for the official data.

  python evals/longmemeval/run.py data.json --budgets 0.05 0.1 0.2 --out results.json
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import random
import re
import statistics
import time
from collections import defaultdict

from nutcracker_ai import NutCracker, extractors, timeparse


def parse_date(s: str) -> dt.datetime:
    m = re.match(r"(\d{4})/(\d{2})/(\d{2})\s*\(\w+\)\s*(\d{2}):(\d{2})", s)
    y, mo, d, h, mi = map(int, m.groups())
    return dt.datetime(y, mo, d, h, mi, tzinfo=dt.timezone.utc)


def history_tokens(rec) -> int:
    return sum(max(1, -(-len(t["content"]) // 4)) + 4 for s in rec["haystack_sessions"] for t in s)


def build_engine(rec, budget, keys_for=None, versions=False):
    ctx = NutCracker(budget + 1, tokenizer=None, reserved_output_tokens=1, keep_recent=1,
                     clear_tool_results=False, user_importance=0)
    evidence, stale = [], []
    for si, (session, date) in enumerate(zip(rec["haystack_sessions"], rec["haystack_dates"])):
        ts = int(parse_date(date).timestamp())
        for ti, turn in enumerate(session):
            kw = {"timestamp": ts} if ti == 0 else {}
            if keys_for is not None:
                ks, vk = keys_for(si, ti, turn)
                if ks:
                    kw["keys"] = ks
                if versions and vk:
                    kw["version_key"] = vk
            role = "assistant" if turn["role"] == "assistant" else "user"
            i = ctx.add(role, turn["content"], **kw)
            if turn.get("has_answer"):
                evidence.append(i)
            if rec.get("_stale_session") == si and turn["role"] == "user" and turn.get("_facts"):
                stale.append(i)
    ctx.user(rec["question"], pinned=True)
    return ctx, evidence, stale


def simulated_keys(rec, recall, noise, seed):
    """Deterministic per turn: every arm and budget sees exactly the same keys."""

    def f(si, ti, turn):
        r = random.Random(f"{seed}:{si}:{ti}")
        if turn["role"] != "user":
            return None, None
        if turn.get("_facts"):
            if r.random() < recall:
                return list(turn["_facts"]), turn.get("_version")
            return None, None
        if r.random() < noise:  # extractors also write facts for unrelated chat
            words = re.findall(r"[a-z]{5,}", turn["content"].lower())[:3]
            return ["user asked about " + " ".join(words)], None
        return None, None
    return f


def file_keys(rows):
    by = {(x["session"], x["turn"]): (x.get("keys") or None, x.get("version_key")) for x in rows}
    return lambda si, ti, turn: by.get((si, ti), (None, None))


def rule_keys(si, ti, turn):
    return (extractors.rules([turn["content"]])[0] or None, None)


def run(data, budgets, keys_mode, recall, noise, keys_file_rows=None):
    rows = []
    for qi, rec in enumerate(data):
        full = history_tokens(rec)
        qdate = parse_date(rec["question_date"])
        trange = timeparse.range_for(rec["question"], qdate)
        if keys_mode == "simulated":
            kf = simulated_keys(rec, recall, noise, qi)
        elif keys_mode == "rules":
            kf = rule_keys
        elif keys_mode == "file":
            kf = file_keys([x for x in keys_file_rows if x["question_id"] == rec["question_id"]])
        else:
            kf = None
        is_abs = rec["question_id"].endswith("_abs")
        for frac in budgets:
            b = max(200, int(full * frac))
            arms = {"recency": (None, False, {}), "focus": (None, False, {"task": ""}),
                    "focus_time": (None, False, {"task": "", "time_range": trange})}
            if kf is not None:
                arms["focus_keys"] = (kf, False, {"task": ""})
                arms["full"] = (kf, True, {"task": "", "time_range": trange})
            for arm, (keys_for, versions, kw) in arms.items():
                ctx, ev, stale = build_engine(rec, b, keys_for, versions)
                if kw.get("time_range") is None:
                    kw.pop("time_range", None)
                t0 = time.perf_counter()
                try:
                    v = ctx.build(**kw) if kw else ctx.build()
                except Exception as e:  # budget too small for pinned + recent
                    rows.append({"qid": rec["question_id"], "type": rec["question_type"], "frac": frac, "arm": arm,
                                 "error": type(e).__name__})
                    continue
                ms = (time.perf_counter() - t0) * 1000
                in_view = {i.id: i for i in v.items}
                found = [e in in_view for e in ev]
                row = {"qid": rec["question_id"], "type": rec["question_type"], "abs": is_abs, "frac": frac,
                       "arm": arm, "budget": b, "tokens": v.report.tokens_in_view, "full": full, "ms": ms,
                       "evidence": len(ev), "recall_any": float(any(found)) if ev else None,
                       "recall_all": float(all(found)) if ev else None,
                       "recall_frac": (sum(found) / len(found)) if ev else None,
                       "had_time_range": trange is not None}
                if stale:
                    shown = [s for s in stale if s in in_view]
                    row["stale_unlabelled"] = float(any(not in_view[s].content.startswith("[SUPERSEDED") for s in shown))
                if v.report.focus is not None:
                    row["coverage"] = v.report.focus.coverage
                rows.append(row)
    return rows


def summarize(rows):
    out = defaultdict(dict)
    keys = sorted({(r["arm"], r["frac"]) for r in rows})
    for arm, frac in keys:
        R = [r for r in rows if r["arm"] == arm and r["frac"] == frac and "error" not in r]
        ans = [r for r in R if r["recall_all"] is not None]
        s = {"n": len(R), "errors": sum(1 for r in rows if r["arm"] == arm and r["frac"] == frac and "error" in r),
             "recall_all": statistics.mean(r["recall_all"] for r in ans) if ans else None,
             "recall_frac": statistics.mean(r["recall_frac"] for r in ans) if ans else None,
             "tokens_share": statistics.mean(r["tokens"] / r["full"] for r in R) if R else None,
             "build_ms_median": statistics.median(r["ms"] for r in R) if R else None}
        by_type = defaultdict(list)
        for r in ans:
            by_type[r["type"]].append(r["recall_all"])
        s["recall_all_by_type"] = {k: statistics.mean(v) for k, v in sorted(by_type.items())}
        ku = [r["stale_unlabelled"] for r in R if "stale_unlabelled" in r]
        if ku:
            s["ku_stale_unlabelled"] = statistics.mean(ku)
        cov_abs = [r["coverage"] for r in R if r.get("abs") and "coverage" in r]
        cov_ans = [r["coverage"] for r in R if not r.get("abs") and "coverage" in r]
        if cov_abs and cov_ans:
            s["abstain_flag_rate_on_abs"] = statistics.mean(c < 0.5 for c in cov_abs)
            s["false_abstain_flag_rate"] = statistics.mean(c < 0.5 for c in cov_ans)
            # probability a random abstention question has lower coverage than a random answerable one (AUROC)
            pairs = [(a < b) + 0.5 * (a == b) for a in cov_abs for b in cov_ans]
            s["coverage_auroc"] = sum(pairs) / len(pairs)
        out[arm][str(frac)] = s
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--budgets", type=float, nargs="+", default=[0.05, 0.1, 0.2])
    ap.add_argument("--keys", default="none", help="none | simulated | rules | path to a keys .jsonl")
    ap.add_argument("--recall", type=float, default=0.8, help="simulated extractor: share of evidence facts found")
    ap.add_argument("--noise", type=float, default=0.5, help="simulated extractor: share of other turns given a fact")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out")
    a = ap.parse_args()
    data = json.load(open(a.data))
    if a.limit:
        data = data[: a.limit]
    mode, rows_file = a.keys, None
    if a.keys not in ("none", "simulated", "rules"):
        mode, rows_file = "file", [json.loads(l) for l in open(a.keys)]
    rows = run(data, a.budgets, None if mode == "none" else mode, a.recall, a.noise, rows_file)
    summary = summarize(rows)
    print(json.dumps(summary, indent=1))
    if a.out:
        json.dump({"summary": summary, "rows": rows, "args": vars(a)}, open(a.out, "w"))


if __name__ == "__main__":
    main()
