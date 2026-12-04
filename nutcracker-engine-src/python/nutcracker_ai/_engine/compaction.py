"""Select entries for oldest-first summary compaction."""
from __future__ import annotations

from typing import Sequence

from ..types import Entry


def select_oldest(entries: Sequence[Entry], covered: set[int], spare: int, max_entries: int) -> list[int]:
    pool = [
        e for e in entries
        if not e.pinned and e.kind != "summary" and e.quarantined is None and e.id not in covered
    ]
    pool = pool[: max(0, len(pool) - spare)]
    calls = {e.tool_call_id for e in pool if e.kind == "tool_call"}
    results = {e.tool_call_id for e in pool if e.kind == "tool_result"}
    chosen = [e.id for e in pool if e.kind not in ("tool_call", "tool_result") or e.tool_call_id in (calls & results)]
    return chosen[:max_entries]
