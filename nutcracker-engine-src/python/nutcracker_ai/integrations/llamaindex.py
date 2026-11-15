"""LlamaIndex bridge: retrieved nodes become untrusted documents, de-duplicated by the engine.

>>> from nutcracker_ai.integrations.llamaindex import add_nodes
>>> ids = add_nodes(engine, retriever.retrieve("question"))
"""
from __future__ import annotations

from typing import Any, Iterable

from ..engine import NutCracker


def add_nodes(engine: NutCracker, nodes: Iterable[Any], *, with_source: bool = True) -> list[int]:
    """Add ``NodeWithScore`` / ``BaseNode`` objects as untrusted documents, best score first.

    Identical chunks (a common result of overlapping retrievals) are stored but left out of the view
    (``DUPLICATE``). Returns entry ids in the order added.
    """
    items = list(nodes)
    items.sort(key=lambda n: -(getattr(n, "score", None) or 0.0))
    rows = []
    for n in items:
        node = getattr(n, "node", n)
        text = node.get_content() if hasattr(node, "get_content") else str(node)
        meta = getattr(node, "metadata", None) or {}
        src = meta.get("file_name") or meta.get("source") or getattr(node, "node_id", None)
        if with_source and src:
            text = f"[source: {src}]\n{text}"
        rows.append({"role": "user", "kind": "document", "content": text})
    return engine.add_many(rows) if rows else []
