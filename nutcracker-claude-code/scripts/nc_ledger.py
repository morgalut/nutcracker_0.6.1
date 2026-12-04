"""Savings ledger: one JSON line per shortened output or restore call, sizes and times only (never content).

Lives in ${NUTCRACKER_HOME:-~/.nutcracker}/savings.jsonl and is NOT pruned with the stored outputs, so the savings
report (nc_savings.py) can show totals since install. Standard library only; never raises.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def path() -> Path:
    return Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker")).expanduser() / "savings.jsonl"


def record(row: dict) -> None:
    try:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": int(time.time()), **row}
        fd = os.open(p, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        pass


def rows() -> list[dict]:
    try:
        with open(path(), encoding="utf-8") as f:
            out = []
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
            return out
    except OSError:
        return []
