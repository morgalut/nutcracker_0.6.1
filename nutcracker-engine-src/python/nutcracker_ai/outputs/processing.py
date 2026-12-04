"""Shared decision and persistence logic for tool output capture."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import store

DISPLAY_CMD = re.compile(r"(^|[;&|]\s*|\bthen\s+|\bdo\s+)(cat|head|sed\s+-n|nl|less|more|bat|diff|git\s+(diff|show|log\s+-p)|awk\s+'NR)\b")
CODE_LINE = re.compile(r"^\s*(def |class |import |from \S+ import |return\b|if |elif |else:|for |while |try:|except|with |@|\}|\{|#include|function |const |let |var |public |private )")

def looks_like_code(text: str) -> bool:
    lines = [l for l in text.splitlines()[:400] if l.strip()]
    if len(lines) < 20:
        return False
    return sum(1 for l in lines if CODE_LINE.match(l)) / len(lines) > 0.25


@dataclass(frozen=True)
class SavedOutput:
    ref: str
    approx_tokens: int
    previous_ref: str | None
    kind: str
    body: str | None


def capture(
    path: Path,
    tool: str,
    text: str,
    call_id: str,
    args: str,
    command: str | None,
    make_ref: Callable[[int], str],
    *,
    preserve_limit: int,
    force: bool = False,
) -> SavedOutput | None:
    approx_tokens = len(text) // 4
    min_tokens = store.env_int("NUTCRACKER_MIN_TOKENS", 4000)
    if not force and approx_tokens < min_tokens // 2:
        return None
    if not force and len(text) <= preserve_limit and ((command and DISPLAY_CMD.search(command)) or looks_like_code(text)):
        return None  # the model asked to read this; give it the real text
    key = (command or "").strip()
    with store.locked(path):
        index = {}
        try:
            index = json.loads(path.with_suffix(".cmds.json").read_text())
        except Exception:
            pass
        prev_id = index.get(key) if key else None
        if not force and prev_id is None and approx_tokens < min_tokens:
            return None
        ctx = store.load_engine(path)
        entry_id = store.store_output(ctx, path, call_id, tool, args, text)
        prev_text = None
        if prev_id is not None:
            try:
                prev_text = store.restore_output(ctx, path, int(prev_id))
            except Exception:
                prev_text = None
        ctx.save(str(path))
        if key:
            index[key] = entry_id
            tmp = path.with_suffix(".cmds.json").with_suffix(".tmp")
            tmp.write_text(json.dumps(index))
            os.replace(tmp, path.with_suffix(".cmds.json"))

    body = store.delta(prev_text, text) if prev_text is not None else None
    kind = "delta" if body is not None else "gist"
    if body is None and approx_tokens >= min_tokens:
        body = store.gist(
            text,
            head=store.env_int("NUTCRACKER_GIST_HEAD", 15),
            tail=store.env_int("NUTCRACKER_GIST_TAIL", 20),
            signals=store.env_int("NUTCRACKER_GIST_SIGNALS", 12),
        )
    return SavedOutput(
        make_ref(entry_id), approx_tokens,
        make_ref(int(prev_id)) if prev_text is not None else None, kind, body,
    )
