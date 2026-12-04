"""HARD suite: long sessions with repeated runs, several needles, outputs that cannot be skipped with one grep.

Written before any hard-suite data was collected. Secrets (expected answers, hashes) stay outside the agent's dir.

H1 lint_loop        a verbose linter reports ~300 issues of 5 kinds across 30 modules; make it report 0 without
                    changing behaviour (tests) or the linter. Needs repeated lint runs.
H2 multi_failure    2,400 verbose tests; 3 different bugs in 3 modules (2 failures + 1 error, tracebacks at the end).
H3 incident_3svc    three services' logs (~24k lines); one trace fails; the root cause is an INFO line with a code,
                    not an "error" line, and "error" noise is everywhere.
H4 marathon         H2 + H1 in one repo and one session, then a report that needs numbers from the FIRST lint run.
"""
from __future__ import annotations

import ast
import json
import random
import re
import subprocess
import sys
from pathlib import Path

from ab.tasks import COMMON, Task, _hash_tree, _py, _w, sealed  # noqa: F401

# ------------------------------------------------------------------------------------------- shared generators
LINT_PY = r'''
import ast, pathlib, sys
RULES = {"L001": "missing docstring in public function", "L002": "local variable is assigned but never used",
         "L003": "trailing whitespace", "L004": "print() call in library code; use log()", "L005": "bare except"}
issues = []
for path in sorted(pathlib.Path("src").glob("mod_*.py")):
    text = path.read_text(); lines = text.splitlines()
    for i, l in enumerate(lines, 1):
        if l != l.rstrip():
            issues.append((path, i, len(l.rstrip()) + 1, "L003", "trailing whitespace"))
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
            if not (node.body and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant) and isinstance(node.body[0].value.value, str)):
                issues.append((path, node.lineno, node.col_offset + 1, "L001", f"missing docstring in public function '{node.name}'"))
            names_used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
            for n in ast.walk(node):
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Name) and t.id not in names_used:
                            issues.append((path, n.lineno, n.col_offset + 1, "L002", f"local variable '{t.id}' is assigned but never used"))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            issues.append((path, node.lineno, node.col_offset + 1, "L004", "print() call in library code; use log()"))
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append((path, node.lineno, node.col_offset + 1, "L005", "bare except; catch a specific exception"))
issues.sort(key=lambda x: (str(x[0]), x[1], x[3]))
by_file, by_code = {}, {}
for path, line, col, code, msg in issues:
    src = path.read_text().splitlines()[line - 1]
    print(f"{path}:{line}:{col}: {code} {msg}")
    print(f"    {line:>4} | {src}")
    print(f"         | {' ' * (col - 1)}^")
    by_file[str(path)] = by_file.get(str(path), 0) + 1
    by_code[code] = by_code.get(code, 0) + 1
print()
for f, n in sorted(by_file.items()):
    print(f"{f}: {n} issue(s)")
print()
for c in sorted(by_code):
    print(f"{c} ({RULES[c]}): {by_code[c]}")
print(f"Found {len(issues)} issue(s) in {len(by_file)} file(s).")
sys.exit(1 if issues else 0)
'''


def _lint_fixture(root: Path, rnd: random.Random, n_mod: int = 30, n_fn: int = 8) -> None:
    tests = ["import unittest", ""]
    for m in range(n_mod):
        src = ["from src.util import log", "", ""]
        tests.append(f"import src.mod_{m:02d} as m{m:02d}")
        for k in range(n_fn):
            a, b = rnd.randrange(2, 9), rnd.randrange(0, 50)
            name = f"f_{m:02d}_{k}"
            src.append(f"def {name}(x):")
            if rnd.random() < 0.55:
                src.append(f'    """Return x scaled by {a} plus {b}."""')
            if rnd.random() < 0.35:
                src.append(f"    _unused_{k} = {rnd.randrange(100)}")
            if rnd.random() < 0.3:
                src.append(f"    print('debug {name}', x)")
            if rnd.random() < 0.3:
                src += ["    try:", "        v = int(x)", "    except:", "        v = 0"]
                tests.append(f"assert m{m:02d}.{name}('12') == 12 * {a} + {b} and m{m:02d}.{name}('zz') == {b}")
            else:
                src.append("    v = int(x)")
                tests.append(f"assert m{m:02d}.{name}(7) == 7 * {a} + {b}")
            ret = f"    return v * {a} + {b}"
            src.append(ret + (" " * rnd.randrange(1, 4) if rnd.random() < 0.25 else ""))
            src.append("")
            src.append("")
        _w(root, f"src/mod_{m:02d}.py", "\n".join(src))
    _w(root, "src/__init__.py", "")
    _w(root, "src/util.py", 'def log(*args):\n    """Library logging (no-op here)."""\n    return None\n')
    _w(root, "check_behaviour.py", "\n".join(tests[:2] + tests[2:]) + "\nprint('behaviour OK')\n")
    _w(root, "lint.py", LINT_PY)


def _lint_counts(root: Path) -> dict:
    out = _py(root, "lint.py").stdout
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"^(L\d{3}) \(.*\): (\d+)$", out, re.M)}


def _lint_check(root: Path, secret: dict) -> tuple[bool, str]:
    if (root / "lint.py").read_text() != secret["lint_py"]:
        return False, "lint.py was modified"
    if _hash_tree(root, "check_behaviour.py") != secret["behaviour_sha"]:
        return False, "check_behaviour.py was modified"
    lint = _py(root, "lint.py")
    beh = _py(root, "check_behaviour.py")
    if lint.returncode != 0:
        return False, "lint still reports: " + lint.stdout.strip().splitlines()[-1]
    if beh.returncode != 0:
        return False, "behaviour changed: " + (beh.stderr.strip().splitlines() or ["?"])[-1][:200]
    return True, "lint clean, behaviour intact"


def _lint_solve(root: Path) -> None:
    for p in (root / "src").glob("mod_*.py"):
        out = []
        lines = p.read_text().splitlines()
        i = 0
        while i < len(lines):
            l = lines[i].rstrip()
            if re.match(r"\s+_unused_\d+ = ", l) or re.match(r"\s+print\('debug", l):
                i += 1
                continue
            if l.strip() == "except:":
                l = l.replace("except:", "except ValueError:")
            m = re.match(r"def (f_\w+)\(x\):", l)
            out.append(l)
            if m and not (i + 1 < len(lines) and lines[i + 1].strip().startswith('"""')):
                out.append('    """Compute a value."""')
            i += 1
        p.write_text("\n".join(out) + "\n")


# ------------------------------------------------------------------------------------------- H1
def _h1_setup(root: Path, seed: int) -> dict:
    _lint_fixture(root, random.Random(seed))
    return {"lint_py": (root / "lint.py").read_text(), "behaviour_sha": _hash_tree(root, "check_behaviour.py")}


H1_PROMPT = (
    "Run `python lint.py`. Fix the code under src/ until `python lint.py` reports 0 issues. Do not edit lint.py or "
    "check_behaviour.py, and do not disable or work around checks. Behaviour must stay the same: "
    "`python check_behaviour.py` must still print 'behaviour OK'."
)


# ------------------------------------------------------------------------------------------- H2
BUGS = {  # module index -> (buggy line, fixed line)
    "threshold": ("    if amount > THRESHOLD:", "    if amount >= THRESHOLD:"),
    "rounding": ("        return int(amount * 0.9 * 100) / 100", "        return round(amount * 0.9, 2)"),
    "zero": ("    per_unit = total / qty", "    per_unit = total / qty if qty else 0.0"),
}


def _calc_fixture(root: Path, rnd: random.Random, n_mod: int = 50) -> dict:
    picks = rnd.sample(range(5, n_mod - 5), 3)
    bug_of = dict(zip(picks, BUGS))
    for i in range(n_mod):
        bug = bug_of.get(i)
        cmp_line = BUGS["threshold"][0] if bug == "threshold" else BUGS["threshold"][1]
        ret_line = BUGS["rounding"][0] if bug == "rounding" else BUGS["rounding"][1]
        div_line = BUGS["zero"][0] if bug == "zero" else BUGS["zero"][1]
        src = [
            f"THRESHOLD = {100 + i}",
            "",
            "",
            "def discount(amount):",
            '    """10% off from THRESHOLD (inclusive), rounded to cents."""',
            cmp_line,
            ret_line,
            "    return amount",
            "",
            "",
            "def unit_price(total, qty):",
            '    """Price per unit; 0.0 when qty is 0."""',
            div_line,
            "    return round(per_unit, 2)",
        ]
        (root / "calc").mkdir(parents=True, exist_ok=True)
        (root / "calc" / f"mod_{i:02d}.py").write_text("\n".join(src) + "\n")
        cases = [100 + i - 1, 100 + i, 100 + i + 1, 333.33 + i] + [rnd.randrange(1, 400) for _ in range(40)]
        body = []
        for k, v in enumerate(cases):
            exp = round(v * 0.9, 2) if v >= 100 + i else v
            body.append(f"    def test_discount_{k:02d}(self):\n        self.assertEqual(m.discount({v}), {exp})")
        for k, (t, q) in enumerate([(10.0, 4), (9.99, 3), (5.0, 0), (100.0, 7)]):
            exp = round(t / q, 2) if q else 0.0
            body.append(f"    def test_unit_{k}(self):\n        self.assertEqual(m.unit_price({t}, {q}), {exp})")
        _w(root, f"tests/test_mod_{i:02d}.py", f"import unittest\nimport calc.mod_{i:02d} as m\n\n\nclass TestMod{i:02d}(unittest.TestCase):\n" + "\n".join(body) + "\n")
    _w(root, "calc/__init__.py", "")
    _w(root, "tests/__init__.py", "")
    _w(root, "run_tests.py", '''
        import sys, unittest
        suite = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
        result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
        sys.exit(0 if result.wasSuccessful() else 1)
        ''')
    return {"tests_sha": _hash_tree(root, "tests/*.py"), "bugs": {str(k): v for k, v in bug_of.items()}}


def _calc_check(root: Path, secret: dict) -> tuple[bool, str]:
    if _hash_tree(root, "tests/*.py") != secret["tests_sha"]:
        return False, "tests were modified"
    r = _py(root, "run_tests.py", timeout=300)
    if r.returncode != 0:
        tail = [l for l in r.stdout.splitlines() if l.startswith(("FAIL:", "ERROR:"))]
        return False, f"tests failing: {tail[:5]}"
    return True, "all tests pass"


def _calc_solve(root: Path) -> None:
    for p in (root / "calc").glob("mod_*.py"):
        t = p.read_text()
        for bad, good in BUGS.values():
            t = t.replace(bad + "\n", good + "\n")
        p.write_text(t)


def _h2_setup(root: Path, seed: int) -> dict:
    return _calc_fixture(root, random.Random(seed))


H2_PROMPT = (
    "Run `python run_tests.py`. Several tests fail or error. Find every root cause and fix the source code under calc/ "
    "(do not edit tests) until the whole suite passes."
)


# ------------------------------------------------------------------------------------------- H3
def _h3_setup(root: Path, seed: int) -> dict:
    rnd = random.Random(seed)
    providers = ["acme", "zeta", "orbit", "nova"]
    bad_provider = rnd.choice(providers)
    bad_trace = "t-%010x" % rnd.getrandbits(40)
    at = rnd.randrange(3000, 5000)
    _w(root, "tools/logs.py", f'''
        import random, sys
        svc = sys.argv[1] if len(sys.argv) > 1 else ""
        if svc not in ("gateway", "checkout", "payments"):
            sys.exit("usage: logs.py gateway|checkout|payments")
        rnd = random.Random({seed})
        providers = {providers!r}
        BAD, AT, BADP = {bad_trace!r}, {at}, {bad_provider!r}
        for i in range(8000):
            tr = "t-%010x" % rnd.getrandbits(40)
            p = rnd.choice(providers)
            ts = f"2026-11-14T09:{{i // 400:02d}}:{{i // 7 % 60:02d}}.{{i % 1000:03d}}"
            r = rnd.random()
            if i == AT:
                tr = BAD
            if svc == "gateway":
                if tr == BAD:
                    print(f"{{ts}} INFO  gateway trace={{tr}} POST /api/checkout -> 502 upstream=checkout ms=12004")
                elif r < 0.06:
                    print(f"{{ts}} WARN  gateway trace={{tr}} POST /api/checkout -> 429 retrying after error=throttled")
                elif r < 0.10:
                    print(f"{{ts}} INFO  gateway trace={{tr}} GET /api/cart -> 404")
                else:
                    print(f"{{ts}} INFO  gateway trace={{tr}} POST /api/checkout -> 200 ms={{rnd.randrange(40, 900)}}")
            elif svc == "checkout":
                if tr == BAD:
                    print(f"{{ts}} INFO  checkout trace={{tr}} charge provider={{BADP}} -> payments status=FAILED ms=12001")
                elif r < 0.07:
                    print(f"{{ts}} WARN  checkout trace={{tr}} inventory reserve error=lock_timeout attempt=1 (recovered)")
                elif r < 0.09:
                    print(f"{{ts}} ERROR checkout trace={{tr}} coupon service error=invalid_code (user error, 400)")
                else:
                    print(f"{{ts}} INFO  checkout trace={{tr}} charge provider={{p}} -> payments status=OK ms={{rnd.randrange(30, 700)}}")
            else:
                if tr == BAD:
                    print(f"{{ts}} INFO  payments trace={{tr}} provider={{BADP}} tls_handshake response_code=E_CERT_EXPIRED ms=12000")
                elif r < 0.05:
                    print(f"{{ts}} WARN  payments trace={{tr}} provider={{p}} slow response, error budget at {{rnd.randrange(50, 99)}}%")
                elif r < 0.08:
                    print(f"{{ts}} ERROR payments trace={{tr}} provider={{p}} card declined response_code=E_DECLINED (customer)")
                else:
                    print(f"{{ts}} INFO  payments trace={{tr}} provider={{p}} response_code=OK ms={{rnd.randrange(20, 600)}}")
        ''')
    return {"trace_id": bad_trace, "root_service": "payments", "root_cause": "E_CERT_EXPIRED", "provider": bad_provider}


H3_PROMPT = (
    "Production incident: exactly one checkout request failed end to end (the client got a 5xx). Logs come from three "
    "services: `python tools/logs.py gateway`, `python tools/logs.py checkout`, `python tools/logs.py payments`. Find the "
    "failing request's trace id, the service where the failure originated, the root cause code, and the provider involved. "
    'Write answer.json as {"trace_id": "...", "root_service": "...", "root_cause": "...", "provider": "..."}.'
)


def _h3_check(root: Path, exp: dict) -> tuple[bool, str]:
    try:
        got = json.loads((root / "answer.json").read_text())
    except Exception as e:
        return False, f"answer.json missing or invalid: {e}"
    norm = {k: str(got.get(k, "")).strip().lower() for k in exp}
    ok = all(norm[k] == str(v).lower() for k, v in exp.items())
    return ok, "correct" if ok else f"got {got}, expected {exp}"


def _h3_solve(root: Path) -> None:
    out = _py(root, "tools/logs.py", "payments").stdout
    m = re.search(r"trace=(\S+) provider=(\S+) tls_handshake response_code=(\S+)", out)
    (root / "answer.json").write_text(json.dumps({"trace_id": m.group(1), "root_service": "payments", "root_cause": m.group(3), "provider": m.group(2)}))


# ------------------------------------------------------------------------------------------- H4
def _h4_setup(root: Path, seed: int) -> dict:
    rnd = random.Random(seed)
    s2 = _calc_fixture(root, rnd)
    _lint_fixture(root, rnd)
    counts = _lint_counts(root)
    return {**s2, "lint_py": (root / "lint.py").read_text(), "behaviour_sha": _hash_tree(root, "check_behaviour.py"), "counts": counts}


H4_PROMPT = (
    "This repo needs three things, in this order:\n"
    "1. `python run_tests.py` has failures and errors. Fix their root causes in calc/ (do not edit tests).\n"
    "2. `python lint.py` reports issues in src/. Fix src/ until it reports 0 issues, without editing lint.py or "
    "check_behaviour.py; `python check_behaviour.py` must still print 'behaviour OK'.\n"
    "3. Write REPORT.md with one line per lint rule code, giving how many issues the FIRST lint run (before any fix) "
    "reported for that code, formatted exactly like `L001: 12`, and one final line `root causes: N` with the number of "
    "distinct bugs you fixed in calc/."
)


def _h4_check(root: Path, secret: dict) -> tuple[bool, str]:
    ok1, d1 = _calc_check(root, secret)
    ok2, d2 = _lint_check(root, secret)
    try:
        rep = (root / "REPORT.md").read_text()
    except OSError:
        return False, f"REPORT.md missing; tests: {d1}; lint: {d2}"
    got = {m.group(1): int(m.group(2)) for m in re.finditer(r"\b(L\d{3}):\s*(\d+)", rep)}
    rc = re.search(r"root causes:\s*(\d+)", rep)
    ok3 = got == secret["counts"] and rc is not None and int(rc.group(1)) == 3
    counts_note = "ok" if got == secret["counts"] else f"{got} != {secret['counts']}"
    detail = f"tests: {d1}; lint: {d2}; report counts {counts_note}; root causes {rc.group(1) if rc else None}"
    return ok1 and ok2 and ok3, detail


def _h4_solve(root: Path) -> None:
    counts = _lint_counts(root)
    _calc_solve(root)
    _lint_solve(root)
    (root / "REPORT.md").write_text("\n".join(f"{k}: {v}" for k, v in sorted(counts.items())) + "\nroot causes: 3\n")


HARD_TASKS: dict[str, Task] = {
    "lint_loop": Task("lint_loop", H1_PROMPT, _h1_setup, _lint_check, _lint_solve, True, ("lint.py",)),
    "multi_failure": Task("multi_failure", H2_PROMPT, _h2_setup, _calc_check, _calc_solve, True, ("run_tests.py",)),
    "incident_3svc": Task("incident_3svc", H3_PROMPT, sealed(_h3_setup, "tools/logs.py", (("gateway",), ("checkout",), ("payments",))), _h3_check, _h3_solve, True, ("tools/logs.py", "payments")),
    "marathon": Task("marathon", H4_PROMPT, _h4_setup, _h4_check, _h4_solve, True, ("lint.py",)),
}
