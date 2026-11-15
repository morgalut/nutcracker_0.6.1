"""Why is a fact missing? And what should the developer be told right now?

``NutCracker.why_missing(needle)`` traces a piece of text through the pipeline and names the stage that
removed it. ``NutCracker.alerts(view)`` turns the report into structured alerts with stable codes.

Privacy: a diagnosis or alert never contains stored text and never contains the needle you searched for.
It identifies the needle by a short SHA-256 prefix and your own ``label``. Entry ids are included.

Stages, in pipeline order (``Finding.stage``) and their codes (``Finding.code``):

==============  ==============================  ==============================================================
Stage           Code                            Meaning
==============  ==============================  ==============================================================
ingest          NOT_INGESTED                    No stored revision contains it: it was never added
ingest          CORRECTED_AWAY                  Only an old revision contains it; ``correct()`` replaced it
filter          QUARANTINED                     You quarantined the entry
filter          DERIVED_FROM_QUARANTINED        Taint: built from something quarantined
filter          DUPLICATE                       Identical document already in the view
compaction      COVERED_BY_SUMMARY              A summary replaced it, and the summary *does* contain it
compaction      LOST_IN_SUMMARY                 A summary replaced it, and the summary does *not* contain it
selection       BUDGET                          Did not fit the token budget
selection       NOT_RELEVANT                    ``build(task=..., min_relevance=...)`` scored it as unrelated to the task
selection       ORPHANED_TOOL_PAIR              Its tool call/result partner is not in the view
clearing        CLEARED                         In the view, but as a short placeholder
view            PRESENT                         In the view with the text intact
==============  ==============================  ==============================================================
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

SEVERITIES = ("info", "warning", "critical")

_SUGGESTIONS = {
    "NOT_INGESTED": "Add the fact with add()/document(); nothing in the stored history contains it.",
    "CORRECTED_AWAY": "An earlier revision had it. restore_revision(id, n) returns it; correct() again if it was removed by mistake.",
    "QUARANTINED": "release(id) if the quarantine was a mistake; otherwise add the fact again from a trusted source.",
    "DERIVED_FROM_QUARANTINED": "Release the quarantined source, or rebuild this entry from clean sources.",
    "DUPLICATE": "Nothing to do: an identical document is in the view.",
    "COVERED_BY_SUMMARY": "Present via the summary. restore(id) returns the original wording.",
    "LOST_IN_SUMMARY": "The summary dropped it. Re-summarize with the fact in the instructions, or release the originals by quarantining the summary.",
    "BUDGET": "pin(id) the entry, raise max_input_tokens, compact() older entries, or lower keep_recent.",
    "NOT_RELEVANT": "Lower min_relevance, add the words or identifiers it shares with the task to task=/query=, or pin(id).",
    "ORPHANED_TOOL_PAIR": "Keep the tool call and its result together: pin both or add the missing half.",
    "CLEARED": "Raise clearing.keep_last, add the tool name to exclude_tools, or pin(id).",
    "PRESENT": "",
}


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class Finding:
    entry_id: int
    revision: int
    current: bool  #: is ``revision`` the entry's latest
    stage: str  #: ingest | filter | compaction | selection | clearing | view
    code: str
    detail: dict[str, Any]  #: ids only, e.g. {"summary": 12}
    action: str  #: suggested corrective action


@dataclass(frozen=True)
class Diagnosis:
    needle_digest: str  #: first 12 hex chars of SHA-256 of the needle (the needle itself is never stored here)
    label: Optional[str]
    trace_id: str  #: the view_digest this diagnosis was made against
    present: bool  #: True if some finding is PRESENT
    findings: tuple[Finding, ...]

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(f.code for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "needle_digest": self.needle_digest, "label": self.label, "trace_id": self.trace_id,
            "present": self.present,
            "findings": [f.__dict__ for f in self.findings],
        }


@dataclass(frozen=True)
class Alert:
    """A structured notice for developers. ``code`` and ``severity`` are stable; match on them, not on text."""

    code: str  #: REQUIRED_FACT_MISSING | TAINT_PROPAGATION | CONTEXT_BUDGET_RISK | BUDGET_DEGRADED | PROVIDER_PROFILE_STALE | PARTIAL_BATCH_COMMIT
    severity: str  #: "warning" | "critical"
    request_id: str  #: view digest prefix (or "batch")
    stage: str
    evidence_ids: tuple[int, ...]
    reason: str  #: never contains stored text
    action: str
    trace: dict[str, Any] = field(default_factory=dict)  #: machine-readable details (ids, numbers, codes)

    def to_json(self) -> str:
        d = dict(self.__dict__)
        d["evidence_ids"] = list(self.evidence_ids)
        return json.dumps(d, sort_keys=True)


def diagnose(
    needle: str, label: Optional[str], hits: Sequence[dict[str, Any]], view: Any, items_by_id: dict[int, Any]
) -> Diagnosis:
    """Build a :class:`Diagnosis` from ``Core.locate`` hits and a view. (Internal; use ``why_missing``.)"""
    excluded = {e.id: e for e in view.excluded}
    trace = view.report.view_digest
    out: list[Finding] = []
    if not hits:
        out.append(Finding(0, 0, False, "ingest", "NOT_INGESTED", {}, _SUGGESTIONS["NOT_INGESTED"]))
        return Diagnosis(digest_of(needle), label, trace, False, tuple(out))
    for h in hits:
        eid, rev, cur = h["id"], h["revision"], h["current"]

        def add(stage: str, code: str, **detail: Any) -> None:
            out.append(Finding(eid, rev, cur, stage, code, detail, _SUGGESTIONS[code]))

        if not cur:
            add("ingest", "CORRECTED_AWAY")
            continue
        ex = excluded.get(eid)
        if ex is not None:
            r = ex.reason
            if r == "COVERED_BY_SUMMARY":
                sid = ex.detail["summary"]
                s_item = items_by_id.get(sid)
                kept = s_item is not None and needle in s_item.content
                add("compaction", "COVERED_BY_SUMMARY" if kept else "LOST_IN_SUMMARY", summary=sid)
            elif r in ("QUARANTINED", "DERIVED_FROM_QUARANTINED", "DUPLICATE", "BUDGET", "ORPHANED_TOOL_PAIR", "NOT_RELEVANT"):
                stage = {"QUARANTINED": "filter", "DERIVED_FROM_QUARANTINED": "filter", "DUPLICATE": "filter"}.get(r, "selection")
                detail = {k: v for k, v in ex.detail.items() if k != "reason"}  # quarantine reason is free text
                add(stage, r, **detail)
            else:  # pragma: no cover - a reason added to the core but not here
                add("selection", "BUDGET", unknown_reason=r)
            continue
        it = items_by_id.get(eid)
        if it is None:  # pragma: no cover - neither included nor excluded: cannot happen
            continue
        if it.state == "cleared":
            add("clearing", "CLEARED")
        elif needle in it.content:
            add("view", "PRESENT")
        else:  # included in full but the text changed on the way (should not happen; reported rather than hidden)
            add("view", "LOST_IN_SUMMARY" if it.state == "summary" else "CLEARED", state=it.state)
    present = any(f.code == "PRESENT" for f in out)
    return Diagnosis(digest_of(needle), label, trace, present, tuple(out))
