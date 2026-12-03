"""Store and restore tool outputs that span multiple engine entries."""
from __future__ import annotations

import json
import os
from pathlib import Path

ENTRY_MAX_BYTES = 1_000_000  # the engine refuses entries over 1 MiB; larger output is stored as several parts


def split_parts(text: str, limit: int = ENTRY_MAX_BYTES) -> list[str]:
    """Split text at line boundaries into parts of at most `limit` UTF-8 bytes; "".join(parts) == text."""
    if len(text.encode("utf-8")) <= limit:
        return [text]
    parts, cur, cur_bytes = [], [], 0
    for line in text.splitlines(keepends=True):
        pieces = [line]
        if len(line.encode("utf-8")) > limit:  # one huge line: cut by characters (<= 4 bytes each)
            step = limit // 4
            pieces = [line[i:i + step] for i in range(0, len(line), step)]
        for piece in pieces:
            n = len(piece.encode("utf-8"))
            if cur and cur_bytes + n > limit:
                parts.append("".join(cur))
                cur, cur_bytes = [], 0
            cur.append(piece)
            cur_bytes += n
    if cur:
        parts.append("".join(cur))
    return parts


def _parts_path(path: Path) -> Path:
    return path.with_suffix(".parts.json")


def _load_parts(path: Path) -> dict:
    try:
        return json.loads(_parts_path(path).read_text())
    except Exception:
        return {}


def store_output(ctx, path: Path, call_id: str, tool: str, args: str, text: str) -> int:
    """Add one tool output (any size) to ctx and return the entry id its ref uses. Caller holds the lock and saves.

    Output over the engine's per-entry limit is stored as continuation entries; <session>.parts.json records them.
    """
    from nutcracker_ai import DuplicateToolCallIdError

    def add(cid: str, chunk: str) -> int:
        try:
            ctx.tool_call(cid, tool, args)
        except DuplicateToolCallIdError:  # replayed/resumed id: keep both, never fail the store
            cid = f"{cid}#{len(ctx)}"
            ctx.tool_call(cid, tool, args)
        return ctx.tool_result(cid, tool, chunk)

    chunks = split_parts(text)
    ids = [add(call_id if k == 0 else f"{call_id}#p{k}", c) for k, c in enumerate(chunks)]
    parts = _load_parts(path)
    key = str(ids[0])
    if len(ids) > 1 or key in parts:
        if len(ids) > 1:
            parts[key] = ids
        else:
            del parts[key]
        tmp = _parts_path(path).with_suffix(".tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(parts, f)
        os.replace(tmp, _parts_path(path))
    return ids[0]


def restore_output(ctx, path: Path, entry_id: int) -> str:
    """Full text of a stored output, joining its parts if it was split."""
    ids = _load_parts(path).get(str(entry_id)) or [entry_id]
    return "".join(ctx.restore(int(i)) for i in ids)


def checked_restore(ctx, path: Path, entry_id: int) -> str:
    ids = _load_parts(path).get(str(entry_id)) or [entry_id]
    if any(ctx.get(int(part)).quarantined is not None for part in ids):
        raise PermissionError("quarantined output cannot be restored")
    return "".join(ctx.restore(int(part)) for part in ids)
