"""Reading strategy helpers: present the evidence a view selected in a structured form.

LongMemEval found the *reading* step decides up to 10 accuracy points even with perfect retrieval: evidence given as
JSON records plus a "chain of note" instruction (first note what each record says, then answer) beat plain text for
every model tested. Our own V4/V5 runs show the other side: how evidence is framed changes whether a model trusts it.
So this is opt-in and should be measured as its own arm, not assumed.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Iterable, Optional

from .types import View

__all__ = ["evidence_json", "CHAIN_OF_NOTE"]

CHAIN_OF_NOTE = (
    "The records below are the evidence selected from the history, oldest first. First write a short note for each "
    "record that is relevant to the question (what it says, its date, whether a later record replaces it). Then answer "
    "using only those notes. If the records do not contain the answer, say you do not know."
)


def evidence_json(view: View, *, roles: Optional[Iterable[str]] = None, indent: Optional[int] = None) -> str:
    """The view's non-system items as a JSON array of ``{"id", "date", "role", "source", "text"}`` records.

    ``text`` is the item exactly as the view renders it (wrappers and SUPERSEDED labels included), so nothing about
    trust or staleness is lost by restructuring. ``roles`` limits which roles are included."""
    keep = set(roles) if roles is not None else None
    out = []
    for it in view.items:
        if it.role == "system" or (keep is not None and it.role not in keep):
            continue
        rec = {"id": it.id, "role": it.role,
               "source": it.tool_name or ("summary" if it.kind == "summary" else it.kind), "text": it.content}
        if it.timestamp is not None:
            rec["date"] = dt.datetime.fromtimestamp(it.timestamp, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")
        out.append(rec)
    return json.dumps(out, ensure_ascii=False, indent=indent)
