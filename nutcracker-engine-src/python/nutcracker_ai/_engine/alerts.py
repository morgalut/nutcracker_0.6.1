"""Construct structured alerts from a completed view."""
from __future__ import annotations

from typing import Sequence

from .. import profiles
from ..diagnostics import Alert, Diagnosis
from ..profiles import ModelProfile
from ..types import View


def collect_alerts(view: View, diagnoses: Sequence[Diagnosis], profile: ModelProfile) -> list[Alert]:
    r = view.report
    rid = r.view_digest[:12]
    out: list[Alert] = []
    for d in diagnoses:
        if not d.present:
            ids = tuple(sorted({f.entry_id for f in d.findings if f.entry_id}))
            out.append(Alert(
                "REQUIRED_FACT_MISSING", "critical", rid, d.findings[0].stage if d.findings else "ingest", ids,
                f"required fact {d.label or d.needle_digest!r} is not in the view: " + ", ".join(sorted(set(d.codes))),
                d.findings[0].action if d.findings else "", {"needle_digest": d.needle_digest, "codes": list(d.codes)},
            ))
    if r.clearing.get("type") == "degraded":
        shortened = tuple(i.id for i in view.items if i.state == "cleared")
        out.append(Alert(
            "BUDGET_DEGRADED", "warning", rid, "selection", shortened[:50],
            f"the recent entries did not fit the budget: {r.clearing['count']} recent tool entries were shortened for this view "
            f"only (saved {r.clearing['tokens_saved']} tokens)",
            "Raise max_input_tokens, lower keep_recent, or give the model restore_tool()/search_tool() to read them on demand.",
            {"count": r.clearing["count"], "tokens_saved": r.clearing["tokens_saved"]},
        ))
    budget_ids = view.excluded_ids("BUDGET")
    ratio = r.tokens_in_view / max(1, r.available_input_tokens)
    if ratio >= 0.9 or budget_ids or (r.estimate_only and ratio >= 0.8):
        out.append(Alert(
            "CONTEXT_BUDGET_RISK", "warning", rid, "selection", budget_ids[:50],
            f"view uses {r.tokens_in_view} of {r.available_input_tokens} tokens ({ratio:.0%})"
            + (f"; {len(budget_ids)} entries left out for budget" if budget_ids else "")
            + ("; counts are approximate" if r.estimate_only else ""),
            "Check the real count with check()/build_checked(), compact() older entries, or raise the budget.",
            {"ratio": round(ratio, 4), "excluded_for_budget": len(budget_ids), "estimate_only": r.estimate_only},
        ))
    tainted = view.excluded_ids("DERIVED_FROM_QUARANTINED")
    if tainted:
        out.append(Alert(
            "TAINT_PROPAGATION", "critical", rid, "filter", tainted[:50],
            f"{len(tainted)} entries were removed because they derive from quarantined content",
            "Review them with why_missing(); release the source if the quarantine was a mistake.",
            {"removed": len(tainted)},
        ))
    untrusted_summaries = tuple(i.id for i in view.items if i.kind == "summary" and i.trust == "untrusted")
    if untrusted_summaries:
        out.append(Alert(
            "TAINT_PROPAGATION", "warning", rid, "compaction", untrusted_summaries[:50],
            f"{len(untrusted_summaries)} summaries in the view were built from untrusted content (they are wrapped)",
            "Quarantine a source to remove every summary built from it.",
            {"untrusted_summaries": len(untrusted_summaries)},
        ))
    age = profiles.age_days(profile)
    if age > profiles.STALE_AFTER_DAYS:
        out.append(Alert(
            "PROVIDER_PROFILE_STALE", "warning", rid, "policy", (),
            f"model profile {profile.id!r} was read from provider documentation {age} days ago "
            f"(limit {profiles.STALE_AFTER_DAYS})",
            "Verify limits with the provider and profiles.register() an updated ModelProfile.",
            {"as_of": profile.as_of, "verified": profile.verified, "age_days": age},
        ))
    return out
