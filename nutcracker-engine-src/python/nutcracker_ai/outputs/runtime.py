"""Local tool-output processing for an explicitly scoped consumer."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from . import store
from .processing import capture


@dataclass(frozen=True)
class CaptureResult:
    ref: str
    replacement: str | None


class NutcrackerRuntime:
    def __init__(self, workspace: str, integration: str, session: str, *, home: Path | None = None):
        if not all((workspace, integration, session)):
            raise ValueError("workspace, integration and session are required")
        scope = json.dumps([workspace, integration, session], ensure_ascii=True)
        self._scope = hashlib.sha256(scope.encode()).hexdigest()
        root = home if home is not None else store.data_home()
        self._path = root / "outputs" / f"{self._scope}.json"

    def prune(self) -> int:
        return store.prune(store.env_int("NUTCRACKER_RETENTION_DAYS", 7), self._path.parent)

    def _ref(self, entry_id: int) -> str:
        return f"nc:{self._scope}:{entry_id}"

    def _entry_id(self, ref: str) -> int:
        prefix, _, entry = ref.rpartition(":")
        if prefix != f"nc:{self._scope}" or not entry.isdecimal():
            raise LookupError("reference is outside this session")
        return int(entry)

    def capture(self, tool: str, text: str, *, call_id: str | None = None,
                arguments: str = "{}", command: str | None = None) -> CaptureResult:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        saved = capture(
            self._path, tool, text, call_id or uuid.uuid4().hex, arguments, command,
            self._ref, preserve_limit=0, force=True,
        )
        assert saved is not None
        body = saved.body
        replacement = body if body is not None and len(body) < 0.8 * len(text) else None
        return CaptureResult(saved.ref, replacement)

    def restore(self, ref: str) -> str:
        entry_id = self._entry_id(ref)
        with store.locked(self._path):
            if not self._path.is_file():
                raise LookupError("session has no saved output")
            ctx = store.load_engine(self._path)
            return store.checked_restore(ctx, self._path, entry_id)

    def grep(self, ref: str, pattern: str, *, limit: int = 40) -> list[tuple[int, str]]:
        regex = re.compile(pattern, re.IGNORECASE)
        matches = ((number, line) for number, line in enumerate(self.restore(ref).splitlines(), 1)
                   if regex.search(line))
        return list(islice(matches, max(0, limit)))

    def search(self, query: str, *, limit: int = 5) -> list[tuple[str, str]]:
        if not self._path.is_file():
            return []
        with store.locked(self._path):
            ctx = store.load_engine(self._path)
            return [(self._ref(hit.id), hit.snippet) for hit in ctx.search(query, limit)
                    if hit.kind == "tool_result" and ctx.get(hit.id).quarantined is None]
