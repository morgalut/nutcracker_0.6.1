"""Validate Python inputs before sending entries to the engine."""
from __future__ import annotations

from typing import Any, Mapping, Optional

from ..errors import InvalidEntryError


_ROW_TYPES: dict[str, tuple] = {
    "role": (str,), "content": (str,), "kind": (str, type(None)), "tool_name": (str, type(None)),
    "tool_call_id": (str, type(None)), "trust": (str, type(None)), "pinned": (bool,), "importance": (int,),
    "tokens": (int, type(None)), "approx": (bool,), "derived_from": (list, tuple, type(None)),
    "timestamp": (int, type(None)), "version_key": (str, type(None)), "keys": (list, tuple, type(None)),
}


def _epoch(value: Any, *, end: bool = False) -> Optional[int]:
    """Unix seconds from int/float/datetime/date (a date means its start, or its last second with ``end``)."""
    import datetime as _dt
    if value is None:
        return None
    if isinstance(value, bool):
        raise InvalidEntryError("INVALID_ENTRY", "timestamp must be a number, datetime or date")
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, _dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=_dt.timezone.utc)
        return int(value.timestamp())
    if isinstance(value, _dt.date):
        t = _dt.datetime(value.year, value.month, value.day, tzinfo=_dt.timezone.utc)
        return int(t.timestamp()) + (86_399 if end else 0)
    raise InvalidEntryError("INVALID_ENTRY", "timestamp must be a number, datetime or date")


def _validate_row(i: int, row: Mapping[str, Any]) -> None:
    """Check field names and types before anything is stored. Messages name the field, never the value."""
    for k, v in row.items():
        types = _ROW_TYPES.get(k)
        if types is None:
            raise InvalidEntryError("INVALID_ENTRY", f"entry {i}: unknown field {k!r}")
        if not isinstance(v, types) or (isinstance(v, bool) and bool not in types and k in ("importance", "tokens")):
            raise InvalidEntryError("INVALID_ENTRY", f"entry {i}: field {k!r} must be {' or '.join(t.__name__ for t in types)}")
    for k in ("role", "content"):
        if k not in row:
            raise InvalidEntryError("INVALID_ENTRY", f"entry {i}: missing field {k!r}")
