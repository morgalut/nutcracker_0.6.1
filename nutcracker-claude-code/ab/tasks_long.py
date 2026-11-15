"""LONG suite: one session that has to do all five basic tasks in turn (20+ turns), so history piles up.

Each sub-task gets its own sub-directory (t1..t5) with a fixture from ab/tasks.py and a different seed.
The checker runs each sub-task's own checker; detail reports how many of the five passed.
"""
from __future__ import annotations

from pathlib import Path

from ab.tasks import TASKS, Task

ORDER = ["failing_test", "log_incident", "api_filter", "config_needle", "build_warning"]


def _setup(root: Path, seed: int) -> dict:
    secrets = {}
    for k, name in enumerate(ORDER, 1):
        d = root / f"t{k}"
        d.mkdir(parents=True, exist_ok=True)
        secrets[name] = TASKS[name].setup(d, seed * 10 + k) or {}
    return secrets


def _check(root: Path, secrets: dict) -> tuple[bool, str]:
    passed, details = 0, []
    for k, name in enumerate(ORDER, 1):
        try:
            ok, d = TASKS[name].check(root / f"t{k}", secrets[name])
        except Exception as e:  # a broken sub-dir must not crash the whole check
            ok, d = False, f"checker error: {e}"
        passed += ok
        details.append(f"t{k} {name}: {'ok' if ok else d}")
    return passed == len(ORDER), f"{passed}/{len(ORDER)} sub-tasks; " + "; ".join(details)


def _solve(root: Path) -> None:
    for k, name in enumerate(ORDER, 1):
        TASKS[name].solve(root / f"t{k}")


PROMPT = (
    "This repository has five independent jobs, one per sub-directory. Do them one after another; for each, `cd` "
    "into its directory first (paths in the instructions are relative to it).\n\n"
    + "\n\n".join(f"Job {k} (directory t{k}/): {TASKS[name].prompt}" for k, name in enumerate(ORDER, 1))
)

LONG_TASKS: dict[str, Task] = {
    "long_haul": Task("long_haul", PROMPT, _setup, _check, _solve, True, ("t1/run_tests.py",)),
}
