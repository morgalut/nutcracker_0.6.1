"""Live A/B harness: the same questions, the same model, four context strategies, real provider token usage.

    pip install nutcracker-ai            # includes the Anthropic SDK
    export ANTHROPIC_API_KEY=...
    python evals/nutbench/live_ab.py --model claude-sonnet-5-5 --seeds 2 --reps 3 --levels L1,L2 \\
        --price-in 3 --price-out 15 --out live_results.jsonl

    python evals/nutbench/live_ab.py --dry-run     # scripted fake provider: verifies the harness, costs nothing

Configurations: A full history, B recent-only truncation (same budget as C), C Nutcracker view, D Nutcracker view +
search_context/restore_context tools. For each model request it records the schema from the benchmark plan
(provider-reported input/output/cached tokens, latency, tool calls, retries, build time) to JSONL, then prints
success rate with bootstrap CIs, paired differences against A and B, median/p95 latency, tokens and cost.
Order is randomized and every task is run under every configuration (paired design). The pricing arguments are
YOUR provider prices per million tokens; nothing is assumed.
"""
from __future__ import annotations

import argparse, json, random, re, statistics, sys, time, types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.nutbench.tasks import all_tasks  # noqa: E402
from evals.nutbench.run import replay, tok, KW  # noqa: E402
from nutcracker_ai import NutCracker  # noqa: E402
from nutcracker_ai.errors import BudgetExceededError  # noqa: E402

CONFIGS = ("A_full", "B_truncate", "C_nutcracker", "D_nutcracker_tools")
INSTRUCTION = "Answer using only the conversation above. Reply with ONLY the exact value, or UNKNOWN if you cannot find it. Question: "


def to_dict(block):
    if isinstance(block, dict):
        return block
    if hasattr(block, "model_dump"):
        return block.model_dump(exclude_none=True)
    return {k: getattr(block, k) for k in ("type", "text", "id", "name", "input") if hasattr(block, k)}


def build_context(cfg, task, window):
    """Return a NutCracker whose build() is the context for configuration `cfg`."""
    if cfg == "A_full":
        c = NutCracker(window, clear_tool_results=False, **KW)
    elif cfg == "B_truncate":
        c = NutCracker(task.budget, clear_tool_results=False, keep_recent=1, user_importance=0, **KW)
    else:
        c = NutCracker(task.budget, **KW)
    for _ in replay(task, c):
        pass
    return c


def run_one(provider, cfg, task, q, level, model, max_rounds=6, run_id="r", rep=0):
    c = build_context(cfg, task, window=1_000_000)
    t0 = time.perf_counter()
    try:
        view = c.build()
    except BudgetExceededError as e:      # a real failure mode: the must-keep entries do not fit the budget
        row = {"run_id": run_id, "variant": cfg, "task_id": task.name, "level": level, "rep": rep, "build_error": e.code, "task_success": False,
               "tool_calls_total": 0, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "cache_write_tokens": 0, "model_latency_ms": 0}
        return False, [row]
    build_ms = (time.perf_counter() - t0) * 1000
    body = c.request(view)
    tools = [c.search_tool("anthropic"), c.restore_tool("anthropic")] if cfg == "D_nutcracker_tools" else None
    msgs = list(body["messages"]) + [{"role": "user", "content": INSTRUCTION + q.text[level]}]
    # merge a trailing user turn with the question (providers require alternating roles)
    if len(msgs) >= 2 and msgs[-2]["role"] == "user":
        a, b = msgs[-2]["content"], msgs[-1]["content"]
        a = [{"type": "text", "text": a}] if isinstance(a, str) else list(a)
        msgs = msgs[:-2] + [{"role": "user", "content": a + [{"type": "text", "text": b}]}]
    system = body.get("system")
    answer, calls, rows, retries = "", 0, [], 0
    for rnd in range(max_rounds):
        t = time.perf_counter()
        try:
            resp = provider.create(model=model, system=system, messages=msgs, tools=tools, max_tokens=256)
        except Exception as e:                      # one retry for transient provider errors, then count as a failure
            retries += 1
            if retries > 1:
                rows.append({"error": repr(e)[:200]}); break
            time.sleep(1.5); continue
        lat = (time.perf_counter() - t) * 1000
        u = resp.usage
        rows.append({
            "run_id": run_id, "variant": cfg, "task_id": task.name, "model": model, "level": level, "round": rnd, "rep": rep,
            "context_tokens": view.report.tokens_in_view, "input_tokens": getattr(u, "input_tokens", 0) or 0,
            "output_tokens": getattr(u, "output_tokens", 0) or 0,
            "cached_tokens": getattr(u, "cache_read_input_tokens", 0) or 0, "cache_write_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
            "context_build_ms": round(build_ms, 2), "model_latency_ms": round(lat), "tool_calls": calls, "retry_count": retries,
            "required_facts_present": int(q.answer in "\n".join(i.content for i in view.items)), "required_facts_total": 1,
        })
        blocks = [to_dict(b) for b in resp.content]
        uses = [b for b in blocks if b.get("type") == "tool_use"]
        if not uses:
            answer = "".join(b.get("text", "") for b in blocks if b.get("type") == "text"); break
        msgs.append({"role": "assistant", "content": blocks})
        results = []
        for u_ in uses:
            calls += 1
            fn = c.run_search_tool if u_["name"] == c.SEARCH_TOOL_NAME else c.run_restore_tool if u_["name"] == c.RESTORE_TOOL_NAME else None
            out = fn(u_["input"]) if fn else "error: unknown tool"
            results.append({"type": "tool_result", "tool_use_id": u_["id"], "content": out})
        msgs.append({"role": "user", "content": results})
    ok = q.answer in answer and not any(w in answer for w in q.wrong_values)
    for r in rows:
        r["task_success"] = ok; r["tool_calls_total"] = calls; r["answer"] = answer[:80]
    return ok, rows


# ------------------------------------------------------------------------------------------ stats
def cost_of(rows, pin, pout, cache_read=0.1, cache_write=1.25):
    return sum(((r.get("input_tokens", 0)) * pin + r.get("cached_tokens", 0) * pin * cache_read + r.get("cache_write_tokens", 0) * pin * cache_write
                + r.get("output_tokens", 0) * pout) / 1e6 for r in rows)


def boot(vals, n=3000, seed=1):
    r = random.Random(seed); m = len(vals)
    if not m:
        return (0, 0, 0)
    ms = sorted(sum(r.choice(vals) for _ in range(m)) / m for _ in range(n))
    return sum(vals) / m, ms[int(.025 * n)], ms[int(.975 * n)]


def report(all_rows, pin, pout):
    by = {c: {} for c in CONFIGS}
    for r in all_rows:
        if "error" in r and "build_error" not in r:
            continue
        by[r["variant"]].setdefault((r["task_id"], r["run_id"].split("-", 1)[1]), []).append(r)
    print(f"\n{'config':20}{'n':>5}{'success':>9}{'95% CI':>16}{'tok/run':>9}{'cost/run $':>12}{'p50 s':>8}{'p95 s':>8}{'tools':>7}")
    ok_by = {}
    for cfg in CONFIGS:
        runs = list(by[cfg].values())
        if not runs:
            continue
        ok = [1.0 if rr[0]["task_success"] else 0.0 for rr in runs]
        ok_by[cfg] = {k: (1.0 if v[0]["task_success"] else 0.0) for k, v in by[cfg].items()}
        toks = [sum(x.get("input_tokens", 0) + x["cached_tokens"] + x["cache_write_tokens"] + x["output_tokens"] for x in rr) for rr in runs]
        lat = sorted(sum(x["model_latency_ms"] for x in rr) / 1000 for rr in runs)
        m, lo, hi = boot(ok)
        print(f"{cfg:20}{len(runs):5}{100*m:8.1f}%{f'[{100*lo:.1f},{100*hi:.1f}]':>16}{statistics.mean(toks):9.0f}{statistics.mean(cost_of(rr, pin, pout) for rr in runs):12.5f}"
              f"{lat[len(lat)//2]:8.2f}{lat[int(len(lat)*.95)]:8.2f}{statistics.mean(rr[0]['tool_calls_total'] for rr in runs):7.2f}")
    print("\npaired success difference (same task, level, repetition):")
    for a, b in (("D_nutcracker_tools", "A_full"), ("D_nutcracker_tools", "B_truncate"), ("D_nutcracker_tools", "C_nutcracker"), ("C_nutcracker", "B_truncate")):
        if a in ok_by and b in ok_by:
            keys = [k for k in ok_by[a] if k in ok_by[b]]
            d = [ok_by[a][k] - ok_by[b][k] for k in keys]
            if d:
                m, lo, hi = boot(d)
                print(f"  {a} - {b}: {100*m:+.1f} pp  [{100*lo:+.1f}, {100*hi:+.1f}]  (n={len(d)})")


# ------------------------------------------------------------------------------------------ providers
class AnthropicProvider:
    def __init__(self, api_key=None):
        import anthropic
        self.client = anthropic.Anthropic(api_key=api_key)

    def create(self, **kw):
        kw = {k: v for k, v in kw.items() if v is not None}
        return self.client.messages.create(**kw)


class FakeProvider:
    """Deterministic stand-in for a model: finds `<entity> ... <value>` in the context, else uses the tools. Costs nothing."""

    def __init__(self, truth):
        self.truth = truth   # question text -> (entity, answer)

    def _usage(self, msgs):
        n = sum(len(json.dumps(m)) for m in msgs) // 4
        return types.SimpleNamespace(input_tokens=n // 5, output_tokens=8, cache_read_input_tokens=n * 4 // 5, cache_creation_input_tokens=0)

    def create(self, model, system, messages, tools, max_tokens):
        text = json.dumps(messages)
        last = messages[-1]
        pending = isinstance(last["content"], list) and any(isinstance(b, dict) and b.get("tool_use_id") == "tu_1" for b in last["content"])
        qs = json.dumps([m for m in messages if m["role"] == "user" and "Reply with ONLY the exact value" in json.dumps(m)][-1:])
        ent, ans = next(((e, a) for k, (e, a) in self.truth.items() if k in qs), ("", ""))
        usage = self._usage(messages)
        if ans and ans in text and not pending:
            return types.SimpleNamespace(content=[{"type": "text", "text": ans}], usage=usage)
        if tools and not pending:
            qtxt = next(k for k in self.truth if k in qs)
            return types.SimpleNamespace(content=[{"type": "tool_use", "id": "tu_1", "name": "search_context", "input": {"query": qtxt}}], usage=usage)
        if ans and ans in json.dumps(last):
            return types.SimpleNamespace(content=[{"type": "text", "text": ans}], usage=usage)
        return types.SimpleNamespace(content=[{"type": "text", "text": "UNKNOWN"}], usage=usage)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-sonnet-5-5"); ap.add_argument("--seeds", type=int, default=2); ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--levels", default="L1,L2"); ap.add_argument("--families", default=""); ap.add_argument("--sizes", default="medium,large")
    ap.add_argument("--price-in", type=float, default=0.0); ap.add_argument("--price-out", type=float, default=0.0)
    ap.add_argument("--out", default=""); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    jobs = []
    for t in all_tasks(a.seeds, tuple(a.sizes.split(","))):
        if a.families and t.family not in a.families.split(","):
            continue
        for q in t.questions:
            for L in a.levels.split(","):
                if L in q.text:
                    for rep in range(a.reps):
                        for cfg in CONFIGS:
                            jobs.append((cfg, t, q, L, rep))
    random.Random(7).shuffle(jobs)
    if a.limit:
        jobs = jobs[: a.limit]
    if a.dry_run:
        truth = {q.text[L]: (q.entity, q.answer) for _, t, q, L, _ in jobs for _ in [0]}
        provider = FakeProvider(truth)
    else:
        provider = AnthropicProvider()
    out = open(a.out, "w") if a.out else None
    rows = []
    for n, (cfg, t, q, L, rep) in enumerate(jobs):
        ok, rr = run_one(provider, cfg, t, q, L, a.model, run_id=f"{cfg}-{t.name}-{t.questions.index(q)}-{L}-{rep}", rep=rep)
        rows += rr
        if out:
            for r in rr:
                out.write(json.dumps(r) + "\n")
        if n % 25 == 0:
            print(f"  {n}/{len(jobs)} runs", file=sys.stderr, flush=True)
    report(rows, a.price_in, a.price_out)


if __name__ == "__main__":
    main()
