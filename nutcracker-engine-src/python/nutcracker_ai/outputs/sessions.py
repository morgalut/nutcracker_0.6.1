"""Session paths, engine loading, locking, and expiration."""
from __future__ import annotations

import contextlib
import os
import re
import time
from pathlib import Path
from typing import Iterator, Optional

REF_RE = re.compile(r"^nc:([0-9A-Za-z_-]{4,64}):(\d+)$")


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def data_home() -> Path:
    return Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker"))


def home() -> Path:
    base = data_home() / "claude-code"
    base.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(base, 0o700)
    return base


def safe_session_id(session_id: str) -> str:
    sid = re.sub(r"[^0-9A-Za-z_-]", "", session_id or "")
    if len(sid) < 4:
        raise ValueError("missing or invalid session_id")
    return sid


def session_path(session_id: str) -> Path:
    return home() / f"{safe_session_id(session_id)}.json"


def short_id(session_id: str) -> str:
    return safe_session_id(session_id)[:8]


def make_ref(session_id: str, entry_id: int) -> str:
    return f"nc:{short_id(session_id)}:{entry_id}"


def session_files(prefix: str = ""):
    """Session files only (<id>.json), never sidecars such as <id>.cmds.json or <id>.stats.jsonl."""
    return [p for p in home().glob(f"{prefix}*.json") if "." not in p.stem]


def parse_ref(ref: str) -> tuple[Path, int]:
    m = REF_RE.match((ref or "").strip())
    if not m:
        raise ValueError('expected a ref like "nc:3f9a2c1b:42"')
    prefix, entry_id = m.group(1), int(m.group(2))
    matches = sorted(session_files(prefix))
    if len(matches) != 1:
        raise LookupError(f"no unique stored session for {prefix!r}")
    return matches[0], entry_id


def latest_session() -> Optional[Path]:
    files = sorted(session_files(), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """Exclusive lock for read-modify-write (parallel tool calls run parallel hooks)."""
    lock = path.with_suffix(".lock")
    with os.fdopen(os.open(lock, os.O_CREAT | os.O_RDWR, 0o600), "r+b") as handle:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


def new_engine():
    from nutcracker_ai import NutCracker

    # tokenizer=None: fast 4-chars-per-token estimate; we only store and search, we never build views here.
    return NutCracker(tokenizer=None)


def load_engine(path: Path):
    from nutcracker_ai import NutCracker

    if path.exists():
        return NutCracker.load(str(path), tokenizer=None)
    return new_engine()


def prune(max_age_days: int, directory: Path | None = None) -> int:
    """Delete stored sessions older than max_age_days. Returns how many were removed."""
    if max_age_days <= 0:
        return 0
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    files = session_files() if directory is None else (
        p for p in directory.glob("*.json") if "." not in p.stem
    )
    for p in files:
        with contextlib.suppress(OSError), locked(p):
            if p.stat().st_mtime < cutoff:
                p.unlink()
                p.with_suffix(".stats.jsonl").unlink(missing_ok=True)
                p.with_suffix(".mcp.jsonl").unlink(missing_ok=True)
                p.with_suffix(".cmds.json").unlink(missing_ok=True)
                p.with_suffix(".parts.json").unlink(missing_ok=True)
                removed += 1
    return removed
