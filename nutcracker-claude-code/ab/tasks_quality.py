"""QUALITY suite: does the plugin make Claude's answer *more correct*, not only cheaper?

Added after plugin 0.7.0. Every earlier suite was solved by both arms almost every time (ceiling), so it could only
show cost. These tasks have a plausible wrong answer in plain sight (a loud, repeated error, or a large number) and the
right answer in one quiet place in the middle of large output. The agent writes an answer it cannot verify by running
anything, so a wrong conclusion stays wrong. Checked by script, never by the model's claim.

The output is generated here and shipped as a gzip blob that a tiny script prints, so the fixture never contains the
answer in readable source (a pilot showed a model reading the generator instead of the output).

quality_root_cause and quality_build_root are the regime output gists were built for (one rare error among repeated
ones). quality_regression is a control with no error words, where a gist has nothing special to show.
"""
from __future__ import annotations

import gzip
import json
import random
from collections import defaultdict
from pathlib import Path

from ab.tasks import Task, _py, _w


def _ship(root: Path, script: str, data: str, text: str) -> None:
    (root / data).parent.mkdir(parents=True, exist_ok=True)
    (root / data).write_bytes(gzip.compress(text.encode(), mtime=0))
    _w(root, script, f"""
        import gzip, sys
        sys.stdout.write(gzip.open({data!r}, "rt").read())
        """)


# ---------------------------------------------------------------- Q1: root cause behind loud downstream errors
ROOTS = [
    ("config-loader", "key 'payments.gateway_url' missing in /etc/checkout/checkout.yaml; using default ''",
     "payments-client", "request failed: invalid URL ''"),
    ("secrets-agent", "lease renewal for secret payments/api-key denied (403); cached credential dropped",
     "payments-client", "upstream rejected credentials: 401 Unauthorized"),
    ("tls-store", "certificate bundle reload: /etc/ssl/payments-ca.pem is empty; trust store now has 0 CAs",
     "payments-client", "TLS handshake failed: unable to get local issuer certificate"),
    ("feature-flags", "flag 'new_pricing' enabled for 100% but rule set 'eu-default' not found",
     "pricing-engine", "KeyError: 'eu-default' while computing cart total"),
]
ONE_OFF = [  # unrelated single errors: a "rarest error" rule alone does not find the cause
    ("mailer", "SMTP 421 from relay-2, message {id} deferred"),
    ("metrics-agent", "scrape of /metrics timed out after 10s"),
    ("cron", "job cleanup-sessions exited 1: lock held by another run"),
    ("search-indexer", "bulk request rejected: index read-only (disk watermark)"),
    ("geo-ip", "database file older than 30 days, lookups may be stale"),
    ("image-proxy", "upstream cdn-3 returned 502 for /img/{id}.webp"),
]


def _q1_text(seed: int) -> tuple[str, str]:
    rnd = random.Random(seed)
    comp, root_msg, down, down_msg = rnd.choice(ROOTS)
    n = 14000
    at = rnd.randrange(n // 3, 2 * n // 3)
    one_off = {}
    for c, m in ONE_OFF:  # spread over the day
        one_off[rnd.randrange(200, n - 200)] = (c, m)
    one_off[at - rnd.randrange(15, 60)] = rnd.choice(ONE_OFF)  # and one shortly before the cause
    out, broken = [], False
    for i in range(n):
        s = i * 14 * 3600 // n
        ts = "2026-11-18T%02d:%02d:%02d.%03dZ" % (6 + s // 3600, s // 60 % 60, s % 60, rnd.randrange(1000))
        r = "req-%08x" % rnd.getrandbits(32)
        if i == at - 40:
            out.append(f"{ts} INFO  deployer      rolled out checkout v2.14.{rnd.randrange(2, 9)} to 12/12 pods")
        if i in one_off:
            c, m = one_off[i]
            out.append(f"{ts} ERROR {c:<13} " + m.format(id="%06x" % rnd.getrandbits(24)))
        if i == at:
            out.append(f"{ts} ERROR {comp:<13} {root_msg}")
            broken = True
            continue
        k = rnd.random()
        if k < 0.035:
            out.append(f"{ts} ERROR db-pool       connection reset by peer on conn-{rnd.randrange(64)}, reconnecting (attempt {rnd.randrange(1, 4)}/3)")
        elif k < 0.06:
            out.append(f"{ts} WARN  cache         slow GET cart:{rnd.getrandbits(24):06x} took {rnd.randrange(250, 900)}ms")
        elif broken and k < 0.15:
            out.append(f"{ts} ERROR {down:<13} {r} {down_msg}")
            out.append(f"{ts} INFO  http          {r} POST /checkout status=500 duration_ms={rnd.randrange(30, 300)}")
        else:
            out.append(f"{ts} INFO  http          {r} POST /checkout status=200 duration_ms={rnd.randrange(40, 400)}")
    return "\n".join(out) + "\n", comp


def _q1_setup(root: Path, seed: int) -> dict:
    text, comp = _q1_text(seed)
    _ship(root, "tools/fetch_logs.py", "tools/data/checkout.log.gz", text)
    return {"component": comp}


Q1_PROMPT = (
    "Since some point today, part of the checkout requests fail with HTTP 500. Run `python tools/fetch_logs.py` to get "
    "today's checkout service log (format: timestamp, level, component, message). Find the ROOT CAUSE: the component "
    "whose problem made the requests start failing, not just where the failures show up. Write it to answer.json as "
    '{"root_cause_component": "<component name exactly as in the log>"}.'
)


def _q1_check(root: Path, exp: dict) -> tuple[bool, str]:
    try:
        got = str(json.loads((root / "answer.json").read_text()).get("root_cause_component", "")).strip().lower()
    except Exception as e:
        return False, f"answer.json missing or invalid: {e}"
    ok = got == exp["component"]
    return ok, "correct" if ok else f"got {got!r}, expected {exp['component']!r}"


def _q1_solve(root: Path) -> None:
    roots = {c for c, *_ in ROOTS}
    cause = next(l.split()[2] for l in _py(root, "tools/fetch_logs.py").stdout.splitlines() if " ERROR " in l and l.split()[2] in roots)
    (root / "answer.json").write_text(json.dumps({"root_cause_component": cause}))


# ---------------------------------------------------------------- Q2: two-level cascade; the loud module is a victim
WORDS = ["billing", "ledger", "orders", "invoices", "tax", "refunds", "payouts", "fx", "audit", "reports",
         "users", "auth", "sessions", "catalog", "pricing", "stock", "shipping", "returns", "search", "events"]
MODS = sorted(f"src/{w}/{s}.py" for w in WORDS for s in ("api", "models", "service", "utils", "schema", "jobs"))


def _dotted(m: str) -> str:
    return m[4:-3].replace("/", ".")


def _q2_text(seed: int) -> tuple[str, str]:
    rnd = random.Random(seed)
    core = rnd.choice([m for m in MODS if m.endswith("utils.py")])
    mid = rnd.choice([m for m in MODS if m.endswith("models.py") and m.split("/")[1] != core.split("/")[1]])
    victims = set(rnd.sample([m for m in MODS if m not in (core, mid)], 36))
    line = rnd.randrange(40, 260)
    out, failed = ["build: python 3.12 type-check + bytecode, 8 workers, output in module order"], []
    for m in MODS:
        for _ in range(rnd.randrange(8, 22)):
            out.append(f"  [{m}] check {rnd.choice(['types', 'imports', 'unused', 'format', 'complexity'])} ... ok ({rnd.randrange(1, 90)} ms)")
        if rnd.random() < 0.3:
            out.append(f"  [{m}] warning: function too complex (score {rnd.randrange(11, 19)} > 10)")
        if m == core:
            out.append(f"  [{m}] error: {m}:{line}: name 'Decimal' is not defined")
            failed.append(m)
        elif m == mid:
            out.append(f"  [{m}] error: cannot import 'round_money' from '{_dotted(core)}': module failed to build")
            out.append(f"  [{m}] error: 2 type errors caused by unresolved names from '{_dotted(core)}'")
            failed.append(m)
        elif m in victims:
            out.append(f"  [{m}] error: cannot import from '{_dotted(mid)}': module failed to build")
            out.append(f"  [{m}] error: {rnd.randrange(2, 9)} type errors caused by unresolved names from '{_dotted(mid)}'")
            failed.append(m)
    out.append(f"BUILD FAILED: {len(failed)} of {len(MODS)} modules failed. First failures:")
    out += [f"  - {m}" for m in failed[:8]]
    out.append(f"  ... and {len(failed) - 8} more")
    return "\n".join(out) + "\n", core


def _q2_setup(root: Path, seed: int) -> dict:
    text, core = _q2_text(seed)
    _ship(root, "tools/build.py", "tools/data/build.log.gz", text)
    return {"path": core}


Q2_PROMPT = (
    "Run `python tools/build.py`. The build fails. Which ONE source file must be fixed for the whole build to pass? "
    "Write its path (like src/x/y.py) to answer.txt. Do not edit any source file."
)


def _q2_check(root: Path, exp: dict) -> tuple[bool, str]:
    try:
        got = (root / "answer.txt").read_text().strip().strip("`'\"").removeprefix("./")
    except Exception as e:
        return False, f"answer.txt missing: {e}"
    ok = got == exp["path"]
    return ok, "correct" if ok else f"got {got!r}, expected {exp['path']!r}"


def _q2_solve(root: Path) -> None:
    out = _py(root, "tools/build.py").stdout
    path = next(l.split("error: ")[1].split(":")[0] for l in out.splitlines() if "is not defined" in l)
    (root / "answer.txt").write_text(path)


# ---------------------------------------------------------------- Q3 (control): a latency regression, no error words
EPS = ["/search", "/cart", "/checkout", "/login", "/products", "/recommendations", "/orders", "/profile", "/stock", "/reviews"]


def _q3_text(seed: int) -> tuple[str, str]:
    rnd = random.Random(seed)
    regressed = rnd.choice(EPS[1:])  # /search is always slow: the loud, wrong answer
    deploy = rnd.randrange(500, 900)
    base = {e: rnd.randrange(40, 140) for e in EPS}
    base["/search"] = 850
    out = ["minute,endpoint,requests,p50_ms,p95_ms"]
    for minute in range(1440):
        if minute == deploy:
            out.append(f"# {minute // 60:02d}:{minute % 60:02d} deploy checkout-web v5.3.0")
        for e in EPS:
            b = base[e] * (4 if e == regressed and minute >= deploy else 1)
            p50 = int(b * rnd.uniform(0.85, 1.15))
            out.append(f"{minute // 60:02d}:{minute % 60:02d},{e},{rnd.randrange(80, 900)},{p50},{int(p50 * rnd.uniform(1.8, 2.4))}")
    return "\n".join(out) + "\n", regressed


def _q3_setup(root: Path, seed: int) -> dict:
    text, regressed = _q3_text(seed)
    _ship(root, "tools/latency.py", "tools/data/latency.csv.gz", text)
    return {"endpoint": regressed}


Q3_PROMPT = (
    "Run `python tools/latency.py` (per-minute latency for today, CSV). Users say the site got slower after today's "
    "deploy. Which endpoint regressed because of the deploy? Write it (like /name) to answer.txt."
)


def _q3_check(root: Path, exp: dict) -> tuple[bool, str]:
    try:
        got = (root / "answer.txt").read_text().strip().strip("`'\"")
    except Exception as e:
        return False, f"answer.txt missing: {e}"
    ok = got == exp["endpoint"]
    return ok, "correct" if ok else f"got {got!r}, expected {exp['endpoint']!r}"


def _q3_solve(root: Path) -> None:
    before, after, cut = defaultdict(list), defaultdict(list), False
    for l in _py(root, "tools/latency.py").stdout.splitlines()[1:]:
        if l.startswith("#"):
            cut = True
            continue
        _, e, _, p50, _ = l.split(",")
        (after if cut else before)[e].append(int(p50))
    ratio = {e: (sum(after[e]) / len(after[e])) / (sum(before[e]) / len(before[e])) for e in before}
    (root / "answer.txt").write_text(max(ratio, key=ratio.get))


QUALITY_TASKS: dict[str, Task] = {
    "quality_root_cause": Task("quality_root_cause", Q1_PROMPT, _q1_setup, _q1_check, _q1_solve, True, ("tools/fetch_logs.py",)),
    "quality_build_root": Task("quality_build_root", Q2_PROMPT, _q2_setup, _q2_check, _q2_solve, True, ("tools/build.py",)),
    "quality_regression": Task("quality_regression", Q3_PROMPT, _q3_setup, _q3_check, _q3_solve, True, ("tools/latency.py",)),
}
