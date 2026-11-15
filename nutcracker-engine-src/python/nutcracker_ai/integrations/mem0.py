"""mem0 bridge: long-term memory outside the window, brought in as *untrusted* documents.

mem0 (``pip install 'nutcracker-ai[mem0]'``) stores facts across sessions. Nutcracker keeps the live context;
mem0 supplies what is not in it. Recalled memories were written from earlier conversations that may have
contained tool output or documents, so they are added as untrusted documents (wrapped, never pinned).

>>> from nutcracker_ai.integrations.mem0 import recall, remember
>>> ids = recall(engine, memory, "what does the user prefer?", user_id="u1")
"""
from __future__ import annotations

from typing import Any, Optional

from ..engine import NutCracker


def _texts(found: Any) -> list[tuple[str, Optional[str]]]:
    rows = found.get("results", []) if isinstance(found, dict) else (found or [])
    return [(r["memory"], r.get("id")) for r in rows if isinstance(r, dict) and r.get("memory")]


def recall(engine: NutCracker, memory: Any, query: str, *, user_id: str, top_k: int = 5, threshold: Optional[float] = None, **kw: Any) -> list[int]:
    """Search mem0 and add each hit as an untrusted document. Returns the new entry ids."""
    found = memory.search(query, top_k=top_k, filters={"user_id": user_id}, threshold=threshold, **kw)
    return [engine.document(f"[memory {mid}] {text}" if mid else text) for text, mid in _texts(found)]


def remember(memory: Any, engine: NutCracker, entry_ids: list[int], *, user_id: str, **kw: Any) -> Any:
    """Store trusted conversation entries (user/assistant messages only) in mem0. Untrusted entries are skipped."""
    msgs = []
    for i in entry_ids:
        e = engine.get(i)
        if e.trust == "trusted" and e.role in ("user", "assistant") and e.kind == "message":
            msgs.append({"role": e.role, "content": engine.restore(i)})
    return memory.add(msgs, user_id=user_id, **kw) if msgs else None
