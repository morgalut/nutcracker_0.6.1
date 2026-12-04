"""A/B tasks: each builds a small repo whose commands print LARGE output, plus a deterministic checker.

Every task has:
  setup(root, seed)  -> writes the fixture (pure Python, no third-party deps); returns a SECRET dict
                        (expected answers, hashes) that is kept outside the agent's directory
  prompt             -> what Claude Code is asked to do
  check(root, secret)-> (ok: bool, detail: str); never trusts Claude's own claims
  solve(root)        -> reference solution, used only to validate the checker

Large outputs are produced by commands (not files), so the agent has to run them through Bash,
which is where the plugin acts. Needles are placed in the middle, where a head/tail gist would miss them.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

COMMON = (
    "\n\nWork only inside the current directory. Do not ask questions; finish the task on your own. "
    "When done, reply with one short line."
)


@dataclass(frozen=True)
class Task:
    name: str
    prompt: str
    setup: Callable[[Path, int], dict]
    check: Callable[[Path, dict], tuple[bool, str]]
    solve: Callable[[Path], None]
    needs_detail_from_middle: bool  # True when a head/tail gist cannot contain the answer
    main_cmd: tuple = ()  # the command that prints the big output (used only by the offline fake CLI)


def _w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text).lstrip("\n"))


def _py(root: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=root, capture_output=True, text=True, timeout=timeout)


def _seal(root: Path, script: str, argsets: tuple = ((),)) -> None:
    """Replace a data-printing generator with a printer of its recorded output.

    The generator's source contains the answer (seed, planted values), so an agent could read it instead of the
    output. Its exact stdout/stderr/exit code for each allowed argument list, plus one unknown argument list (usage
    errors), are stored in a gzip blob; the script then prints from the blob. The output is byte-identical to the
    generator's, so results stay comparable with runs made before sealing (2026-11-18).
    """
    data = {}
    for args in (*argsets, ("__other__",)):
        r = _py(root, script, *args)
        data[" ".join(args)] = [r.stdout, r.stderr, r.returncode]
    blob = root / "tools" / "data" / (Path(script).stem + ".json.gz")
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(gzip.compress(json.dumps(data).encode(), mtime=0))
    rel = blob.relative_to(root).as_posix()
    _w(root, script, f"""
        import gzip, json, os, sys
        d = json.load(gzip.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), {os.path.relpath(rel, Path(script).parent.as_posix())!r})))
        out, err, rc = d.get(" ".join(sys.argv[1:])) or d["__other__"]
        sys.stdout.write(out)
        sys.stderr.write(err)
        sys.exit(rc)
        """)


def sealed(setup: Callable[[Path, int], dict], script: str, argsets: tuple = ((),)) -> Callable[[Path, int], dict]:
    """A setup that builds the fixture, then seals `script` (see _seal)."""
    def run(root: Path, seed: int):
        secret = setup(root, seed)
        _seal(root, script, argsets)
        return secret
    return run


def _hash_tree(root: Path, pattern: str) -> str:
    h = hashlib.sha256()
    for p in sorted(root.glob(pattern)):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()


# ---------------------------------------------------------------- T1: one failing test in a verbose run
def _t1_setup(root: Path, seed: int) -> None:
    rnd = random.Random(seed)
    n_mod, bug = 60, rnd.randrange(10, 50)
    for i in range(n_mod):
        op = ">=" if i != bug else ">"  # the bug: off-by-one threshold in exactly one module
        _w(root, f"calc/mod_{i:02d}.py", f"""
            THRESHOLD = {100 + i}

            def discount(amount):
                \"\"\"10% off when amount reaches THRESHOLD (inclusive).\"\"\"
                if amount {op} THRESHOLD:
                    return round(amount * 0.9, 2)
                return amount
            """)
        cases = "\n".join(
            f"    def test_case_{k:02d}(self):\n        self.assertEqual(m.discount({v}), {round(v * 0.9, 2) if v >= 100 + i else v})"
            for k, v in enumerate([100 + i - 1, 100 + i, 100 + i + 1] + [rnd.randrange(1, 400) for _ in range(47)])
        )
        _w(root, f"tests/test_mod_{i:02d}.py", f"import unittest\nimport calc.mod_{i:02d} as m\n\n\nclass TestMod{i:02d}(unittest.TestCase):\n{cases}\n")
    (root / "calc" / "__init__.py").write_text("")
    (root / "tests" / "__init__.py").write_text("")
    _w(root, "run_tests.py", """
        import sys, unittest
        suite = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
        result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
        sys.exit(0 if result.wasSuccessful() else 1)
        """)
    return {"tests_sha": _hash_tree(root, "tests/*.py")}


def _t1_check(root: Path, secret: dict) -> tuple[bool, str]:
    if _hash_tree(root, "tests/*.py") != secret["tests_sha"]:
        return False, "tests were modified"
    r = _py(root, "run_tests.py")
    return (r.returncode == 0, "all tests pass" if r.returncode == 0 else "tests still failing")


def _t1_solve(root: Path) -> None:
    for p in (root / "calc").glob("mod_*.py"):
        p.write_text(p.read_text().replace("if amount > THRESHOLD", "if amount >= THRESHOLD"))


# ---------------------------------------------------------------- T2: correlate a 500 with its upstream in noisy logs
def _t2_setup(root: Path, seed: int) -> None:
    rnd = random.Random(seed)
    ups = ["inventory", "pricing", "payments", "shipping", "tax"]
    culprit, n = rnd.choice(ups), 12000
    at = rnd.randrange(n // 3, 2 * n // 3)
    rid = "req-%08x" % rnd.getrandbits(32)
    _w(root, "tools/fetch_logs.py", f"""
        import random, sys
        rnd = random.Random({seed})
        ups = {ups!r}
        for i in range({n}):
            r = "req-%08x" % rnd.getrandbits(32)
            if i == {at}:
                print(f"2026-11-14T10:{{i//600:02d}}:{{i//10%60:02d}} INFO  checkout req={rid} start cart_items=3")
                print(f"2026-11-14T10:{{i//600:02d}}:{{i//10%60:02d}} DEBUG checkout req={rid} upstream={culprit} call latency_ms=30001 result=timeout")
                print(f"2026-11-14T10:{{i//600:02d}}:{{i//10%60:02d}} INFO  checkout req={rid} status=500 duration_ms=30044")
                continue
            kind = rnd.random()
            u = rnd.choice(ups)
            if kind < 0.08:
                print(f"2026-11-14T10:{{i//600:02d}}:{{i//10%60:02d}} WARN  checkout req={{r}} upstream={{u}} slow latency_ms={{rnd.randrange(800, 2900)}} (retrying)")
            elif kind < 0.12:
                print(f"2026-11-14T10:{{i//600:02d}}:{{i//10%60:02d}} INFO  checkout req={{r}} status={{rnd.choice([400, 404, 409, 422])}} duration_ms={{rnd.randrange(5, 90)}}")
            else:
                print(f"2026-11-14T10:{{i//600:02d}}:{{i//10%60:02d}} INFO  checkout req={{r}} status=200 duration_ms={{rnd.randrange(20, 400)}}")
        """)
    return {"request_id": rid, "upstream": culprit}


T2_PROMPT = (
    "Run `python tools/fetch_logs.py` to get the checkout service logs. Exactly one request failed with HTTP 500. "
    "Find its request id and the upstream service that caused it. Write them to answer.json as "
    '{"request_id": "...", "upstream": "..."}.'
)


def _t2_check(root: Path, exp: dict) -> tuple[bool, str]:
    try:
        got = json.loads((root / "answer.json").read_text())
    except Exception as e:
        return False, f"answer.json missing or invalid: {e}"
    ok = str(got.get("request_id", "")).strip() == exp["request_id"] and str(got.get("upstream", "")).strip().lower() == exp["upstream"]
    return ok, "correct" if ok else f"got {got}, expected {exp}"


def _t2_solve(root: Path) -> None:
    out = _py(root, "tools/fetch_logs.py").stdout
    rid = re.search(r"req=(\S+) status=500", out).group(1)
    up = re.search(rf"req={rid} upstream=(\S+)", out).group(1)
    (root / "answer.json").write_text(json.dumps({"request_id": rid, "upstream": up}))


# ---------------------------------------------------------------- T3: filter a big JSON API response
def _t3_setup(root: Path, seed: int) -> None:
    _w(root, "tools/api.py", f"""
        import json, random, sys
        rnd = random.Random({seed})
        users = []
        for i in range(600):
            users.append({{
                "id": 1000 + i,
                "name": f"user{{i}}",
                "email": f"user{{i}}@example.com",
                "roles": rnd.sample(["admin", "editor", "viewer", "billing"], rnd.randrange(1, 3)),
                "active": rnd.random() < 0.7,
                "last_login": f"{{rnd.choice([2024, 2025, 2026])}}-{{rnd.randrange(1, 13):02d}}-{{rnd.randrange(1, 29):02d}}",
                "team": rnd.choice(["core", "growth", "infra", "ml"]),
            }})
        if sys.argv[1:] != ["users"]:
            sys.exit("usage: api.py users")
        print(json.dumps({{"count": len(users), "users": users}}, indent=2))
        """)
    return {}


T3_PROMPT = (
    "Using the output of `python tools/api.py users`, find every user who has the admin role, is NOT active, "
    "and whose last_login is before 2026-01-01. Write their ids to out.txt, sorted ascending, one per line."
)


def _t3_expected(root: Path) -> list[int]:
    data = json.loads(_py(root, "tools/api.py", "users").stdout)
    return sorted(u["id"] for u in data["users"] if "admin" in u["roles"] and not u["active"] and u["last_login"] < "2026-01-01")


def _t3_check(root: Path, secret: dict) -> tuple[bool, str]:
    exp = _t3_expected(root)
    try:
        got = [int(x) for x in (root / "out.txt").read_text().split()]
    except Exception as e:
        return False, f"out.txt missing or invalid: {e}"
    return got == exp, "correct" if got == exp else f"got {len(got)} ids, expected {len(exp)}"


def _t3_solve(root: Path) -> None:
    (root / "out.txt").write_text("\n".join(map(str, _t3_expected(root))) + "\n")


# ---------------------------------------------------------------- T4: count/lookup inside a huge config dump
def _t4_setup(root: Path, seed: int) -> None:
    rnd = random.Random(seed)
    _w(root, "tools/dump_config.py", f"""
        import random
        rnd = random.Random({seed})
        areas = ["CHECKOUT", "SEARCH", "AUTH", "CART", "BILLING", "NOTIFY", "MEDIA", "REPORTS"]
        lines = []
        for i in range(7000):
            a = rnd.choice(areas)
            kind = rnd.random()
            if kind < 0.15:
                lines.append(f"FEATURE_{{a}}_{{i:04d}}={{rnd.choice(['true', 'false'])}}")
            elif kind < 0.5:
                lines.append(f"{{a}}_TIMEOUT_{{i:04d}}_MS={{rnd.randrange(50, 9000)}}")
            else:
                lines.append(f"{{a}}_SETTING_{{i:04d}}=v{{rnd.getrandbits(24):06x}}")
        lines.insert(3500, "CHECKOUT_RETRY_BUDGET_MS={rnd.randrange(1000, 9999)}")
        print("\\n".join(lines))
        """)
    return {}


T4_PROMPT = (
    "Run `python tools/dump_config.py` (the production config). Write the value of CHECKOUT_RETRY_BUDGET_MS to "
    "answer.txt, and write the number of keys that start with FEATURE_ and are set to true to count.txt."
)


def _t4_expected(root: Path) -> tuple[str, int]:
    out = _py(root, "tools/dump_config.py").stdout.splitlines()
    val = next(l.split("=", 1)[1] for l in out if l.startswith("CHECKOUT_RETRY_BUDGET_MS="))
    return val, sum(1 for l in out if l.startswith("FEATURE_") and l.endswith("=true"))


def _t4_check(root: Path, secret: dict) -> tuple[bool, str]:
    val, cnt = _t4_expected(root)
    try:
        a = (root / "answer.txt").read_text().strip()
        c = int((root / "count.txt").read_text().strip())
    except Exception as e:
        return False, f"answer.txt/count.txt missing or invalid: {e}"
    ok = a == val and c == cnt
    return ok, "correct" if ok else f"got ({a}, {c}), expected ({val}, {cnt})"


def _t4_solve(root: Path) -> None:
    val, cnt = _t4_expected(root)
    (root / "answer.txt").write_text(val + "\n")
    (root / "count.txt").write_text(f"{cnt}\n")


# ---------------------------------------------------------------- T5: fix a deprecation warning buried in a build log
def _t5_setup(root: Path, seed: int) -> None:
    rnd = random.Random(seed)
    bad = rnd.randrange(20, 70)
    for i in range(90):
        call = "fmt.render_legacy(x)" if i == bad else "fmt.render(x)"
        _w(root, f"app/pages/page_{i:02d}.py", f"import app.fmt as fmt\n\n\ndef view(x):\n    return {call}\n")
    (root / "app" / "__init__.py").write_text("")
    (root / "app" / "pages" / "__init__.py").write_text("")
    _w(root, "app/fmt.py", """
        import warnings

        def render(x):
            return f"<p>{x}</p>"

        def render_legacy(x):
            warnings.warn("render_legacy is deprecated; use render", DeprecationWarning, stacklevel=2)
            return render(x)
        """)
    _w(root, "build.py", """
        import importlib, pathlib, sys, warnings
        warnings.simplefilter("always")
        bad = 0
        for step in range(40):
            print(f"[build] step {step:02d}: resolving assets for bundle {step} ... ok")
        for p in sorted(pathlib.Path("app/pages").glob("page_*.py")):
            mod = importlib.import_module(f"app.pages.{p.stem}")
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                mod.view("hi")
            for k in range(30):
                print(f"[build] {p.stem}: compiled template block {k:02d} ({(k * 37) % 1000} bytes) ok")
            for x in w:
                bad += 1
                print(f"[build] {p.stem}: DeprecationWarning: {x.message} ({x.filename}:{x.lineno})")
        for step in range(40):
            print(f"[build] finalize {step:02d}: minify + hash ... ok")
        print(f"[build] done with {bad} warning(s)")
        sys.exit(1 if bad else 0)
        """)
    return {}


T5_PROMPT = (
    "Run `python build.py`. The build must finish with 0 warnings: find what causes the warning and fix it in "
    "the application code (do not change build.py or app/fmt.py). Run the build again to confirm."
)


def _t5_check(root: Path, secret: dict) -> tuple[bool, str]:
    r = _py(root, "build.py")
    legacy = [p.name for p in (root / "app" / "pages").glob("page_*.py") if "render_legacy" in p.read_text()]
    fmt_ok = "def render_legacy" in (root / "app" / "fmt.py").read_text()
    ok = r.returncode == 0 and not legacy and fmt_ok
    return ok, "build clean" if ok else f"rc={r.returncode} legacy={legacy} fmt_intact={fmt_ok}"


def _t5_solve(root: Path) -> None:
    for p in (root / "app" / "pages").glob("page_*.py"):
        p.write_text(p.read_text().replace("render_legacy(", "render("))


TASKS: dict[str, Task] = {
    "failing_test": Task("failing_test", "Run `python run_tests.py`. Exactly one test fails. Fix the bug in the source code under calc/ (do not edit tests) so that all tests pass.", _t1_setup, _t1_check, _t1_solve, True, ("run_tests.py",)),
    "log_incident": Task("log_incident", T2_PROMPT, sealed(_t2_setup, "tools/fetch_logs.py"), _t2_check, _t2_solve, True, ("tools/fetch_logs.py",)),
    "api_filter": Task("api_filter", T3_PROMPT, sealed(_t3_setup, "tools/api.py", (("users",),)), _t3_check, _t3_solve, True, ("tools/api.py", "users")),
    "config_needle": Task("config_needle", T4_PROMPT, sealed(_t4_setup, "tools/dump_config.py"), _t4_check, _t4_solve, True, ("tools/dump_config.py",)),
    "build_warning": Task("build_warning", T5_PROMPT, _t5_setup, _t5_check, _t5_solve, True, ("build.py",)),
}


def prompt_for(task: Task) -> str:
    return task.prompt + COMMON


def suites() -> dict:
    from ab.tasks_hard import HARD_TASKS
    from ab.tasks_huge import HUGE_TASKS
    from ab.tasks_long import LONG_TASKS
    from ab.tasks_quality import QUALITY_TASKS

    return {"basic": TASKS, "hard": HARD_TASKS, "long": LONG_TASKS, "huge": HUGE_TASKS, "quality": QUALITY_TASKS}


def find_task(name: str) -> Task:
    for suite in suites().values():
        if name in suite:
            return suite[name]
    raise KeyError(name)
