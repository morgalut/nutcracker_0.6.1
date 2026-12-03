"""Prepare view options and attach diagnostic results after a build."""
from __future__ import annotations

import json
from typing import Any, Callable, Optional, Sequence, Union

from ..diagnostics import Alert, Diagnosis
from ..errors import InvalidEntryError, RequiredFactMissingError
from ..types import View
from .ingest import _epoch


def encode_focus(
    task: Optional[str],
    query: Optional[str],
    min_relevance: float,
    query_weight: float,
    time_range: Optional[tuple[Any, Any]],
    time_strict: bool,
) -> Optional[str]:
    focus = None
    if time_range is not None and task is None and query is None:
        task = ""
    if task is not None or query is not None:
        if not 0.0 <= float(min_relevance) <= 1.0:
            raise InvalidEntryError("INVALID_ENTRY", "min_relevance must be between 0 and 1")
        tr = None
        if time_range is not None:
            lo, hi = _epoch(time_range[0]), _epoch(time_range[1], end=True)
            if lo is None or hi is None or lo > hi:
                raise InvalidEntryError("INVALID_ENTRY", "time_range must be (start, end) with start <= end")
            tr = [lo, hi]
        focus = json.dumps({"task": task or "", "query": query or "", "query_weight": float(query_weight),
                            "min_relevance": float(min_relevance), "time_range": tr,
                            "time_strict": bool(time_strict)})
    return focus


def attach_diagnostics(
    view: View,
    require: Optional[Sequence[Union[str, tuple[str, str]]]],
    why_missing: Callable[..., Diagnosis],
    collect_alerts: Callable[..., list[Alert]],
) -> tuple[list[Diagnosis], list[Alert]]:
    diagnoses: list[Diagnosis] = []
    for n, item in enumerate(require or ()):
        label, needle = item if isinstance(item, tuple) else (f"required[{n}]", item)
        diagnoses.append(why_missing(needle, label=label, view=view))
    alerts = collect_alerts(view, diagnoses=diagnoses)
    view.alerts = tuple(alerts)
    view.diagnoses = tuple(diagnoses)
    return diagnoses, alerts


def require_present(diagnoses: Sequence[Diagnosis]) -> None:
    if any(not d.present for d in diagnoses):
        err = RequiredFactMissingError(
            "REQUIRED_FACT_MISSING", f"{sum(not d.present for d in diagnoses)} required fact(s) are not in the view"
        )
        err.diagnoses = tuple(d for d in diagnoses if not d.present)
        raise err
