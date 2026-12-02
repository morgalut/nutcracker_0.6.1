"""Define model-facing tools and format their results."""
from __future__ import annotations

import json
from typing import Any, Callable, Mapping, Union

from ..types import Entry, SearchHit


def _definition(p: str, name: str, desc: str, schema: dict[str, Any]) -> dict[str, Any]:
    if p == "anthropic":
        return {"name": name, "description": desc, "input_schema": schema}
    if p == "google":
        return {"function_declarations": [{"name": name, "description": desc, "parameters": schema}]}
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": schema}}


def restore_definition(provider: str, name: str) -> dict[str, Any]:
    desc = (
        "Return the full stored text of an earlier conversation entry that was cleared or left out to save "
        "space. Use the id shown in the placeholder, for example 'stored as entry 42' or 'restore(42)'."
    )
    schema = {"type": "object", "properties": {"id": {"type": "integer", "description": "entry id"}}, "required": ["id"]}
    return _definition(provider, name, desc, schema)


def search_definition(provider: str, name: str) -> dict[str, Any]:
    desc = (
        "Find earlier conversation entries (including ones cleared or left out to save space) that match "
        "your words. Returns entry ids with a short snippet; then call restore_context with an id "
        "to read the whole entry. Keyword search: use distinctive words, names or numbers from what you remember."
    )
    schema = {"type": "object", "properties": {"query": {"type": "string", "description": "words, an identifier or a number that was in the entry"}}, "required": ["query"]}
    return _definition(provider, name, desc, schema)


def run_restore(
    arguments: Union[str, Mapping[str, Any]], max_chars: int, get: Callable[[int], Entry], restore: Callable[[int], str]
) -> str:
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
        entry_id = args["id"]
        if isinstance(entry_id, bool) or not isinstance(entry_id, int):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        return "error: expected arguments like {\"id\": 42}"
    try:
        info = get(entry_id)
    except Exception:
        return f"error: no entry {entry_id}"
    if info.quarantined is not None:
        return f"error: entry {entry_id} is quarantined and cannot be restored"
    seen, todo = set(), list(info.derived_from) + list(info.covers)
    while todo:  # walk the lineage; no build() needed, so earlier views stay valid
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        src = get(n)
        if src.quarantined is not None:
            return f"error: entry {entry_id} derives from quarantined content and cannot be restored"
        todo += list(src.derived_from) + list(src.covers)
    text = restore(entry_id)
    if len(text) > max_chars:
        return text[:max_chars] + f"\n[... {len(text) - max_chars} more characters not shown; entry {entry_id} is {len(text)} characters]"
    return text


def run_search(
    arguments: Union[str, Mapping[str, Any]], max_hits: int, search: Callable[..., list[SearchHit]]
) -> str:
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
        q = args["query"]
        if not isinstance(q, str) or not q.strip():
            raise TypeError
    except (ValueError, KeyError, TypeError):
        return "error: expected arguments like {\"query\": \"words that were in the entry\"}"
    hits = search(q, limit=max(1, min(int(max_hits), 20)))
    if not hits:
        return "no matches (try fewer or different words, or an identifier such as a name or number)"
    out = []
    for h in hits:
        what = h.kind + (f" {h.tool_name}" if h.tool_name else "")
        out.append(f"entry {h.id} ({what}): ...{h.snippet}...")
    return "\n".join(out)
