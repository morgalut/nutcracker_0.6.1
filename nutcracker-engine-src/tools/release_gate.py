#!/usr/bin/env python3
"""Release gate: refuse to publish anything that fails these checks. Emits a RELEASE_GATE_FAILED alert as JSON.

    python tools/release_gate.py source            # repository checks
    python tools/release_gate.py artifacts dist/   # built wheels and sdist

Exit code 0 = pass, 1 = fail. Used by the repo-root .github/workflows/engine-release.yml; `publish` depends on it.
"""
from __future__ import annotations

import json
import re
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
failures: list[str] = []


def check(ok: bool, what: str) -> None:
    if not ok:
        failures.append(what)


def read(p: str) -> str:
    return (ROOT / p).read_text(encoding="utf-8")


def source() -> None:
    check((ROOT / "LICENSE").is_file() and "Permission is hereby granted" in read("LICENSE"), "LICENSE file missing or not the MIT text")
    py = read("pyproject.toml")
    check('license-files = ["LICENSE"]' in py, "pyproject.toml does not include LICENSE in distributions")
    v_py = re.search(r'^version\s*=\s*"([^"]+)"', py, re.M)
    v_rs = re.search(r'^version\s*=\s*"([^"]+)"', read("crates/interfaces/context-python/Cargo.toml"), re.M)
    check(bool(v_py and v_rs and v_py.group(1) == v_rs.group(1)), f"version mismatch: pyproject={v_py and v_py.group(1)} cargo={v_rs and v_rs.group(1)}")
    check(not (ROOT / "dist").exists() or not any((ROOT / "dist").iterdir()), "stale dist/ directory is not empty (old artifacts could be published)")
    for f in ROOT.glob("**/*.py"):
        if "target" in f.parts or ".venv" in f.parts or f.name == "release_gate.py":
            continue
        check("contextkeep" not in f.read_text(encoding="utf-8", errors="ignore"), f"old project name 'contextkeep' still in {f.relative_to(ROOT)}")
    check("[project.optional-dependencies]" in py and "anthropic" in py and "google-genai" in py, "default SDK dependencies missing in pyproject.toml")
    check((ROOT / "docs/evidence/adversarial_results.json").is_file(), "docs/evidence/adversarial_results.json missing (run evals/adversarial.py)")


def artifacts(d: str) -> None:
    dist = Path(d)
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    check(bool(wheels), f"no wheels in {d}")
    check(len(sdists) == 1, f"expected exactly one sdist in {d}, found {len(sdists)}")
    for w in wheels:
        with zipfile.ZipFile(w) as z:
            names = z.namelist()
            check(any(n.endswith("licenses/LICENSE") or n.endswith(".dist-info/LICENSE") for n in names), f"{w.name}: LICENSE not in wheel")
            check(any(re.search(r"nutcracker_ai/_core\..*(so|pyd)$", n) for n in names), f"{w.name}: compiled _core missing")
            check("nutcracker_ai/py.typed" in names, f"{w.name}: py.typed missing")
            meta = next((z.read(n).decode() for n in names if n.endswith(".dist-info/METADATA")), "")
            check("Requires-Python: >=3.10" in meta, f"{w.name}: Requires-Python not >=3.10")
            check("License-Expression: MIT" in meta, f"{w.name}: License-Expression: MIT missing")
            check("Requires-Dist: anthropic" in meta and "Requires-Dist: google-genai" in meta, f"{w.name}: default SDK dependencies missing")
            check(not any("contextkeep" in n for n in names), f"{w.name}: contains old name")
            check(not any(n.startswith("tests/") or "/tests/" in n for n in names), f"{w.name}: tests shipped inside the wheel")
    for s in sdists:
        with tarfile.open(s) as t:
            names = t.getnames()
        for need in ("LICENSE", "Cargo.lock", "pyproject.toml", "crates/application/context-manager/Cargo.toml",
                     "crates/application/context-assembly/Cargo.toml",
                     "crates/interfaces/context-python/src/lib.rs", "python/nutcracker_ai/__init__.py"):
            check(any(n.endswith("/" + need) for n in names), f"{s.name}: {need} missing (a build from the sdist would fail)")


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("source", "artifacts"):
        print(__doc__)
        return 2
    source() if argv[0] == "source" else artifacts(argv[1])
    if failures:
        print(json.dumps({
            "code": "RELEASE_GATE_FAILED", "severity": "critical", "stage": argv[0],
            "reason": f"{len(failures)} release check(s) failed", "failures": failures,
            "action": "Fix every listed item; publishing is blocked until this gate passes.",
        }, indent=2))
        return 1
    print(f"release gate '{argv[0]}': PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
