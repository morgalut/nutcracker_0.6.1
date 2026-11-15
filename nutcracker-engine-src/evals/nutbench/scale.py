"""Local resource costs at growing session sizes: CPU time, memory, disk, latency percentiles.

    python evals/nutbench/scale.py [--sizes 1000,5000,20000,50000] [--out scale.json]

Targets ("relaxed / servers", chosen by the maintainer): build p95 < 200 ms, search p95 < 50 ms,
index < 500 MB. Reports PASS/FAIL against them instead of hiding misses.
"""
import argparse, gc, json, os, random, resource, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.nutbench.tasks import _noise, SERVICES  # noqa: E402
from nutcracker_ai import NutCracker  # noqa: E402

TARGETS = {"build_p95_ms": 200, "search_p95_ms": 50, "index_mb": 500}


def rss_mb():
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS"):
                return int(line.split()[1]) / 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def run(n_entries):
    r = random.Random(5)
    gc.collect(); base = rss_mb()
    c = NutCracker(30_000, tokenizer=None, reserved_output_tokens=0, per_message_overhead_tokens=0)
    needles = []
    t0 = time.perf_counter(); i = 0
    while len(c) < n_entries:
        i += 1
        text = _noise(r, i)
        if i % 97 == 0:
            ent = f"svc-{r.choice(SERVICES)}-{i}"
            val = f"{r.randint(1000, 9999)}-Q{r.randint(10, 99)}"
            text += f"\nIMPORTANT: deploy token for {ent} is {val}\n"; needles.append((ent, val))
        c.tool_call(f"c{i}", "bash", '{"command": "run %d"}' % i); c.tool_result(f"c{i}", "bash", text)
        if i % 40 == 0:
            c.user(f"continue with step {i}")
    add_s = time.perf_counter() - t0
    gc.collect(); mem = rss_mb() - base
    builds = []
    for k in range(40):
        c.tool_call(f"x{k}", "bash", "{}"); c.tool_result(f"x{k}", "bash", _noise(r, k))
        t = time.perf_counter(); c.build(); builds.append((time.perf_counter() - t) * 1000)
    qs = [f"deploy token for {e}" for e, _ in needles[-30:]] + [f"{e} credentials" for e, _ in needles[-20:]]
    searches, ok = [], 0
    for (ent, val), q in zip(needles[-30:] + needles[-20:], qs):
        t = time.perf_counter(); h = c.search(q, 5); searches.append((time.perf_counter() - t) * 1000)
        ok += any(val in c.restore(x.id) for x in h[:3])
    legacy = []
    for q in qs[:10]:
        t = time.perf_counter(); c._core.locate(q); legacy.append((time.perf_counter() - t) * 1000)
    entries, terms, idx_bytes = c._core.search_stats()
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.json"
        t = time.perf_counter(); c.save(p); save_s = time.perf_counter() - t
        size = p.stat().st_size / 1e6
        t = time.perf_counter(); NutCracker.load(p, tokenizer=None); load_s = time.perf_counter() - t
    res = {
        "entries": len(c), "add_per_s": round(len(c) / add_s), "rss_mb_delta": round(mem), "index_mb": round(idx_bytes / 1e6, 1), "terms": terms,
        "build_p50_ms": round(pct(builds, .5), 1), "build_p95_ms": round(pct(builds, .95), 1),
        "search_p50_ms": round(pct(searches, .5), 2), "search_p95_ms": round(pct(searches, .95), 2), "search_top3_hit": f"{ok}/{len(searches)}",
        "legacy_scan_p50_ms": round(pct(legacy, .5), 1), "save_s": round(save_s, 2), "load_s": round(load_s, 2), "session_file_mb": round(size, 1),
    }
    res["meets_targets"] = res["build_p95_ms"] < TARGETS["build_p95_ms"] and res["search_p95_ms"] < TARGETS["search_p95_ms"] and res["index_mb"] < TARGETS["index_mb"]
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--sizes", default="1000,5000,20000,50000"); ap.add_argument("--out"); a = ap.parse_args()
    out = []
    for n in map(int, a.sizes.split(",")):
        r = run(n); out.append(r); print(json.dumps(r), flush=True)
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)
