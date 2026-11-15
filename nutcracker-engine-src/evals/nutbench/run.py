"""NutBench runner: configurations A-D x tasks, search-quality ablation, cost with prompt caching.

    python -m evals.nutbench.run [--seeds 4] [--out results.json]      (run from the repo root)

No model is called. The "agent" is a scripted policy with noisy queries (see tasks.py levels); it measures what
context management and retrieval make *possible*, not how well a particular LLM uses it. `live_ab.py` runs the
same tasks against real providers.
"""
from __future__ import annotations

import argparse, json, random, re, statistics, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.nutbench.tasks import FAMILIES, all_tasks  # noqa: E402
from nutcracker_ai import NutCracker  # noqa: E402
from evals.nutbench.fake_embedder import embedder as fake_embedder  # noqa: E402

MODES = ("legacy", "keywords", "keywords+cosine", "all", "all+embeddings(fake)")
from nutcracker_ai.errors import BudgetExceededError  # noqa: E402

KW = dict(reserved_output_tokens=0, per_message_overhead_tokens=0, tokenizer=None)
CACHE_READ, CACHE_WRITE = 0.1, 1.25
LEVELS = ["L0", "L1", "L2", "L3"]


def tok(s: str) -> int:
    return max(1, len(s) // 4)


def replay(task, c: NutCracker):
    """Feed the task into `c`; return step->entry ids and the plain (id, text, tokens) list a naive agent would hold."""
    ids, plain, n = {}, [], 0
    for i, st in enumerate(task.steps):
        n += 1
        if st.role == "user":
            ids[i] = [c.user(st.text)]; plain.append(st.text)
        elif st.role == "doc":
            ids[i] = [c.document(st.text)]; plain.append(st.text)
        elif st.role == "tool":
            a = c.tool_call(f"c{n}", st.tool, st.args); b = c.tool_result(f"c{n}", st.tool, st.text)
            ids[i] = [a, b]; plain += [st.args, st.text]
        elif st.role == "correct":
            c.correct(ids[st.target][0], st.text); plain.append(st.text)  # append-only baselines just see a new message
        yield i, st, plain


def prefix_cost(prev, cur):
    pre = 0
    for a, b in zip(prev, cur):
        if a != b:
            break
        pre += b[1]
    tot = sum(x[1] for x in cur)
    return pre * CACHE_READ + (tot - pre) * CACHE_WRITE, tot


def run_views(task):
    """One pass over the session: per-turn billed cost and final view text for A, B, C."""
    c = NutCracker(task.budget, **KW)
    out = {"A": {"cost": 0.0, "peak": 0, "fits": True}, "B": {"cost": 0.0, "peak": 0}, "C": {"cost": 0.0, "peak": 0, "ms": []}}
    prevA, prevB, prevC = [], [], []
    plain_items = []
    for i, st, plain in replay(task, c):
        # A: full history
        curA = [(k, tok(t)) for k, t in enumerate(plain)]
        cost, tot = prefix_cost(prevA, curA); prevA = curA
        out["A"]["peak"] = max(out["A"]["peak"], tot)
        if tot > task.window:
            out["A"]["fits"] = False
        out["A"]["cost"] += cost
        # B: newest messages that fit the same budget
        keep, t = [], 0
        for k in range(len(plain) - 1, -1, -1):
            x = tok(plain[k])
            if t + x > task.budget:
                break
            keep.append((k, x)); t += x
        curB = list(reversed(keep))
        cost, tot = prefix_cost(prevB, curB); prevB = curB
        out["B"]["cost"] += cost; out["B"]["peak"] = max(out["B"]["peak"], tot)
        # C: Nutcracker
        t0 = time.perf_counter()
        try:
            v = c.build()
        except BudgetExceededError:
            out["C"]["errors"] = out["C"].get("errors", 0) + 1   # typed, catchable: the must-keep entries do not fit
            out["C"]["ms"].append((time.perf_counter() - t0) * 1000)
            continue
        out["C"]["ms"].append((time.perf_counter() - t0) * 1000)
        curC = [(it.id, it.state, it.tokens) for it in v.items]
        curC2 = [((a, b), n) for a, b, n in curC]
        cost, tot = prefix_cost(prevC, curC2); prevC = curC2
        out["C"]["cost"] += cost; out["C"]["peak"] = max(out["C"]["peak"], tot)
    out["A"]["text"] = "\n".join(plain) if out["A"]["fits"] else ""
    out["B"]["text"] = "\n".join(plain[len(plain) - len(curB):])
    try:
        v = c.build()
        out["C"]["text"] = "\n".join(it.content for it in v.items)
        out["C"]["view_tokens"] = v.report.tokens_in_view
        out["C"]["alerts"] = sorted({a.code for a in v.alerts})
    except BudgetExceededError:
        out["C"]["errors"] = out["C"].get("errors", 0) + 1
        out["C"]["text"] = ""; out["C"]["view_tokens"] = task.budget; out["C"]["alerts"] = ["BUDGET_ERROR_AT_QUESTION"]
    out["session"] = c
    return out


# ------------------------------------------------------------------ the scripted agent (noisy queries, bounded calls)
ID_RE = re.compile(r"[A-Za-z]+-[A-Za-z0-9\-]+|T-\d+")


def queries_for(q):
    qs = [q]
    ids = ID_RE.findall(q)
    if ids:
        qs.append(" ".join(ids))
    words = [w for w in re.findall(r"[A-Za-z0-9\-]+", q) if len(w) > 3]
    if words:
        qs.append(" ".join(words[-3:]))
    return qs[:3]


def legacy_search(c, q):
    """The previous behaviour: exact substring scan (core.locate)."""
    hits = json.loads(c._core.locate(q))
    return [(h["id"], c.restore(h["id"])[:160]) for h in hits if h["current"]][:5]


def make_search(c, mode):
    if mode == "legacy":
        return lambda q: legacy_search(c, q)
    if mode == "all+embeddings(fake)":
        return lambda q: [(h.id, h.snippet) for h in c.search(q, 5)]
    mask = {"keywords": 1, "keywords+cosine": 3, "all": 7}[mode]
    return lambda q: [(h.id, h.snippet) for h in c.search(q, 5, channels=mask)]


def agent_with_tools(c, search, answer, question_text, max_search=3, max_restore=2):
    calls, new_tokens, seen = 0, 0, set()
    for q in queries_for(question_text):
        if calls >= max_search:
            break
        calls += 1
        t0 = time.perf_counter(); hits = search(q); dt = (time.perf_counter() - t0) * 1000
        new_tokens += sum(tok(s) + 12 for _, s in hits)
        if any(answer in s for _, s in hits):
            return True, calls, new_tokens, dt
        for eid, _ in hits:
            if eid in seen or len(seen) >= max_restore:
                continue
            seen.add(eid); calls += 1
            txt = c.run_restore_tool({"id": eid}); new_tokens += tok(txt)
            if answer in txt:
                return True, calls, new_tokens, dt
    return False, calls, new_tokens, 0.0


def bootstrap(vals, n=2000, seed=1):
    if not vals:
        return (0, 0, 0)
    r = random.Random(seed); m = len(vals)
    means = sorted(sum(r.choice(vals) for _ in range(m)) / m for _ in range(n))
    return (sum(vals) / m, means[int(0.025 * n)], means[int(0.975 * n)])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--seeds", type=int, default=4); ap.add_argument("--out"); a = ap.parse_args()
    rows, retr = [], []
    for task in all_tasks(a.seeds):
        res = run_views(task)
        c = res.pop("session")
        c_emb = NutCracker(task.budget, embedder=fake_embedder, **KW)
        for _ in replay(task, c_emb):
            pass
        c_emb.sync_embeddings()
        vtext = res["C"]["text"]
        for q in task.questions:
            lvls = ["L4"] if task.family == "hop" and "L4" in q.text else LEVELS
            for L in lvls:
                text = q.text[L]
                base = {"task": task.name, "family": task.family, "level": L, "answer": q.answer}
                for cfg in ("A", "B", "C"):
                    ok = q.answer in res[cfg]["text"] and (cfg != "A" or res["A"]["fits"])
                    rows.append({**base, "config": cfg, "ok": ok, "calls": 0, "extra_tokens": 0, "session_cost": res[cfg]["cost"], "peak_tokens": res[cfg]["peak"]})
                for mode in MODES:
                    m = {"keywords": "keywords"}.get(mode, mode)
                    s = make_search(c if mode != "all+embeddings(fake)" else c_emb, m)
                    if q.answer in vtext:
                        ok, calls, extra, dt = True, 0, 0, 0.0
                    else:
                        ok, calls, extra, dt = agent_with_tools(c, s, q.answer, text)
                    rows.append({**base, "config": "D:" + mode, "ok": ok, "calls": calls, "extra_tokens": extra, "session_cost": res["C"]["cost"] + extra * CACHE_WRITE + calls * res["C"]["view_tokens"] * CACHE_READ,
                                 "peak_tokens": res["C"]["peak"], "search_ms": dt})
                # retrieval quality independent of the view: where does the evidence rank?
                if q.answer not in vtext:
                    for mode in MODES:
                        hits = make_search(c if mode != "all+embeddings(fake)" else c_emb, mode)(text)
                        rank = next((i + 1 for i, (eid, sn) in enumerate(hits) if q.answer in c.restore(eid)), 0)
                        retr.append({"family": task.family, "level": L, "mode": mode, "rank": rank})
        rows.append({"task": task.name, "family": task.family, "config": "meta", "build_ms": res["C"]["ms"], "alerts": res["C"]["alerts"], "A_fits": res["A"]["fits"], "A_peak": res["A"]["peak"], "build_errors": res["C"].get("errors", 0)})
    if a.out:
        json.dump({"rows": rows, "retrieval": retr}, open(a.out, "w"))
    report(rows, retr)


def report(rows, retr):
    qrows = [r for r in rows if r["config"] != "meta"]
    cfgs = ["A", "B", "C", "D:legacy", "D:keywords", "D:keywords+cosine", "D:all", "D:all+embeddings(fake)"]
    print("\n== Success by configuration (all questions; 95% bootstrap CI) ==")
    for cfg in cfgs:
        v = [1.0 if r["ok"] else 0.0 for r in qrows if r["config"] == cfg]
        m, lo, hi = bootstrap(v)
        cost = statistics.mean(r["session_cost"] for r in qrows if r["config"] == cfg) / 1e3
        calls = statistics.mean(r["calls"] for r in qrows if r["config"] == cfg)
        print(f"{cfg:20} n={len(v):4}  success {100*m:5.1f}% [{100*lo:4.1f},{100*hi:4.1f}]  cost {cost:8.0f}k  tool calls/q {calls:4.2f}")
    print("\n== D success by query distance (L0 exact .. L3 vocabulary mismatch, L4 hop) ==")
    for L in ["L0", "L1", "L2", "L3", "L4"]:
        line = f"{L}: "
        for cfg in ("C", "D:legacy", "D:keywords", "D:keywords+cosine", "D:all", "D:all+embeddings(fake)"):
            v = [r["ok"] for r in qrows if r["config"] == cfg and r["level"] == L]
            if v:
                line += f"{cfg.replace('D:','')}={100*sum(v)/len(v):5.1f}%  "
        print(line)
    print("\n== Success by family (config C vs D:all) ==")
    for fam in FAMILIES:
        c = [r["ok"] for r in qrows if r["config"] == "C" and r["family"] == fam]
        d = [r["ok"] for r in qrows if r["config"] == "D:all" and r["family"] == fam]
        b = [r["ok"] for r in qrows if r["config"] == "B" and r["family"] == fam]
        if c:
            print(f"{fam:12} truncation {100*sum(b)/len(b):5.1f}%   view-only {100*sum(c)/len(c):5.1f}%   +search/restore {100*sum(d)/len(d):5.1f}%")
    print("\n== Retrieval rank of the evidence entry (questions whose answer was NOT in the view) ==")
    for mode in MODES:
        rs = [r["rank"] for r in retr if r["mode"] == mode]
        if rs:
            hit1 = sum(1 for x in rs if x == 1) / len(rs); hit5 = sum(1 for x in rs if 0 < x <= 5) / len(rs)
            mrr = sum(1 / x for x in rs if x) / len(rs)
            print(f"{mode:18} n={len(rs):4} recall@1 {100*hit1:5.1f}%  recall@5 {100*hit5:5.1f}%  MRR {mrr:.3f}")
    print("\n  recall@1 by query distance:")
    for L in ["L0", "L1", "L2", "L3", "L4"]:
        line = f"  {L}: "
        for mode in MODES:
            rs = [r["rank"] for r in retr if r["mode"] == mode and r["level"] == L]
            if rs:
                line += f"{mode}={100*sum(1 for x in rs if x == 1)/len(rs):5.1f}% (n={len(rs)})  "
        print(line)
    ms = [m for r in rows if r["config"] == "meta" for m in r["build_ms"]]
    ms.sort()
    print(f"\nbuild per turn: p50 {ms[len(ms)//2]:.2f} ms  p95 {ms[int(len(ms)*.95)]:.2f} ms  max {ms[-1]:.1f} ms  (n={len(ms)})")
    print("builds that raised BudgetExceededError:", sum(r.get("build_errors", 0) for r in rows if r["config"] == "meta"), "(over", len(ms), "builds)")
    print("full-history baseline exceeded the 200k window in", sum(1 for r in rows if r["config"] == "meta" and not r["A_fits"]), "of", sum(1 for r in rows if r["config"] == "meta"), "tasks")


if __name__ == "__main__":
    main()
