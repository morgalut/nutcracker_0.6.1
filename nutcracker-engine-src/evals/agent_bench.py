"""Held-out agent-session benchmark (no model calls, deterministic).

Simulates a long coding-agent session the library has never seen (seeded generator, planted facts and user
constraints at known positions), replays it turn by turn under four context policies, and measures what an agent
actually pays for and keeps:
  * billed input cost with prompt caching (cached prefix 0.1x, new tokens 1.25x, uncached 1.0x of a token unit)
  * mean/peak view size
  * user constraints still visible / planted facts visible or one restore() away at the end
  * how often the cached prefix survives from one turn to the next
Run: python evals/agent_bench.py [--turns 300] [--budget 30000] [--seed 11] [--out results.json]
"""
import argparse, json, random, time
from nutcracker_ai import NutCracker, ClearToolResults

TOOLS = ["read_file", "bash", "write_file", "grep"]


def make_session(turns, seed):
    r = random.Random(seed)
    steps, facts, rules = [], [], []
    rule_texts = ["Always report money in EUR, never USD.", "Never touch the /prod directory.", "Use 4-space indentation only."]
    plant_at = sorted(r.sample(range(5, turns - 40), 8))
    rule_at = {3: 0, turns // 5: 1, turns // 2: 2}
    for t in range(turns):
        if t in rule_at:
            steps.append(("user", rule_texts[rule_at[t]])); rules.append((len(steps), rule_texts[rule_at[t]]))
        elif t % 25 == 0:
            steps.append(("user", f"Next: continue with module {t // 25}."))
        tool = r.choice(TOOLS)
        if tool == "write_file":
            args = {"path": f"src/m{t}.py", "content": "def f():\n    pass\n" * r.randint(60, 220)}
        else:
            args = {"command": f"{tool} target_{t}"}
        out = f"[{tool}] output {t}\n" + "line of log output with details " * r.randint(30, 260)
        if t in plant_at:
            k = len(facts); val = f"{r.randint(1000, 9999)}-{r.choice('QXZWK')}{r.randint(10, 99)}"
            out += f"\nIMPORTANT: deploy token for service-{k} is {val}\n"; facts.append((f"service-{k}", val))
        steps.append(("tool", tool, json.dumps(args), out))
    steps.append(("user", "Wrap up."))
    return steps, facts, rules


def feed(c, step, n):
    if step[0] == "user":
        return c.user(step[1])
    _, tool, args, out = step
    c.tool_call(f"c{n}", tool, args); return c.tool_result(f"c{n}", tool, out)


def tail_view(items, budget):
    keep, tot = [], 0
    for it in reversed(items):
        if tot + it[2] > budget: break
        keep.append(it); tot += it[2]
    return list(reversed(keep))


def run(policy, steps, facts, rules, budget):
    kw = dict(reserved_output_tokens=0, per_message_overhead_tokens=0, tokenizer=None)
    c = None
    if policy == "rev5_defaults":
        c = NutCracker(budget, user_importance=0, clear_tool_results=ClearToolResults(clear_inputs=False, gist_chars=0, clear_down_to=1.0), **kw)
    elif policy == "new_defaults":
        c = NutCracker(budget, **kw)
    plain = []  # for tail / full: (id, text, tokens)
    prev, billed, sizes, hits, builds, secs = [], 0.0, [], 0, 0, 0.0
    n = 0
    for step in steps:
        n += 1
        if c is not None:
            feed(c, step, n)
        else:
            if step[0] == "user": plain.append((f"u{n}", step[1], max(1, len(step[1]) // 4)))
            else:
                plain.append((f"k{n}a", step[2], max(1, len(step[2]) // 4))); plain.append((f"k{n}r", step[3], max(1, len(step[3]) // 4)))
        if step[0] == "user" or step is steps[-1] or n % 1 == 0:
            t0 = time.perf_counter()
            if c is not None:
                v = c.build(); cur = [(i.id, i.state, i.tokens) for i in v.items]
            else:
                cur = [(i[0], "full", i[2]) for i in (plain if policy == "full_history" else tail_view(plain, budget))]
            secs += time.perf_counter() - t0; builds += 1
            # cached prefix = longest common prefix with previous request (ids+state identical)
            pre = 0
            for a, b in zip(prev, cur):
                if a != b: break
                pre += b[2]
            tot = sum(x[2] for x in cur)
            new = tot - pre
            billed += pre * 0.1 + new * 1.25
            hits += pre > 0.5 * tot; sizes.append(tot); prev = cur
    # end-state recall
    res = {"billed_cost_units": round(billed), "mean_view_tokens": round(sum(sizes) / len(sizes)), "peak_view_tokens": max(sizes),
           "cache_hit_turns_pct": round(100 * hits / builds, 1), "build_ms_mean": round(1000 * secs / builds, 2)}
    if c is not None:
        v = c.build(); text = "\n".join(i.content for i in v.items)
        ids_in_view = {i.id for i in v.items if i.state == "full"}
        fv = rv = dropped = 0
        for name, val in facts:
            if val in text: fv += 1
            else:
                codes = c.why_missing(val).codes
                if "CLEARED" in codes: rv += 1      # a placeholder with the id is in the view: one restore() away
                else: dropped += 1                 # stored, but the agent has no pointer to it
        res["facts_visible"] = fv; res["facts_one_restore_away"] = rv; res["facts_invisible"] = dropped
        res["rules_visible"] = sum(rt in text for _, rt in rules)
    else:
        last = [x for x in (plain if policy == "full_history" else tail_view(plain, budget))]
        # tail policy has no store; reconstruct text from steps for visibility
        keep_ids = {x[0] for x in last}
        txt = []
        n = 0
        for step in steps:
            n += 1
            if step[0] == "user":
                if f"u{n}" in keep_ids: txt.append(step[1])
            else:
                if f"k{n}r" in keep_ids: txt.append(step[3])
        text = "\n".join(txt)
        res["facts_visible"] = sum(v in text for _, v in facts); res["facts_one_restore_away"] = 0; res["facts_invisible"] = len(facts) - res["facts_visible"]
        res["rules_visible"] = sum(rt in text for _, rt in rules)
    res["facts_total"] = len(facts); res["rules_total"] = len(rules)
    return res


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--turns", type=int, default=300); ap.add_argument("--budget", type=int, default=30000)
    ap.add_argument("--seed", type=int, default=11); ap.add_argument("--out"); a = ap.parse_args()
    steps, facts, rules = make_session(a.turns, a.seed)
    out = {"turns": a.turns, "budget": a.budget, "seed": a.seed, "policies": {}}
    for p in ("full_history", "tail_truncation", "rev5_defaults", "new_defaults"):
        out["policies"][p] = run(p, steps, facts, rules, a.budget)
    print(json.dumps(out, indent=1))
    if a.out: json.dump(out, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
