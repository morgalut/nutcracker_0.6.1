"""Deterministic diagnostics for chronological context tails and statistical extremes.

These are evaluation signals, NOT replacement relevance scores. Never use raw
entropy/quantiles to override pinned, trust, authorization or dependency rules.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import mean
from typing import Sequence


def _validate(values: Sequence[float]) -> list[float]:
    out = [float(x) for x in values]
    if not out or any(not math.isfinite(x) for x in out):
        raise ValueError("expected nonempty finite numeric observations")
    return out


def quantile(values: Sequence[float], q: float) -> float:
    """Type-7 empirical quantile with linear interpolation, q in [0,1]."""
    xs = sorted(_validate(values))
    if not math.isfinite(q) or not 0 <= q <= 1:
        raise ValueError("q must be between zero and one")
    h = (len(xs) - 1) * q
    lo = math.floor(h)
    return xs[lo] + (xs[min(lo + 1, len(xs) - 1)] - xs[lo]) * (h - lo)


def tail_conditional_mean(values: Sequence[float], *, q: float = 0.95, side: str = "right") -> float:
    """Empirical expected shortfall: mean of observations beyond inclusive q threshold.

    With ties, the tail can contain more than (1-q) of observations; this is
    documented and deliberate for deterministic monitoring, not a financial CVaR estimator.
    """
    xs = _validate(values)
    if side not in {"left", "right"}:
        raise ValueError("side must be left or right")
    threshold = quantile(xs, q if side == "right" else 1 - q)
    tail = [x for x in xs if x >= threshold] if side == "right" else [x for x in xs if x <= threshold]
    return mean(tail)


def truncated_empirical(values: Sequence[float], *, lower: float = -math.inf, upper: float = math.inf) -> tuple[list[float], float]:
    """Condition the empirical distribution on [lower, upper]. Returns retained observations and mass.

    An empty retained set is rejected because conditional normalization is undefined.
    """
    xs = _validate(values)
    if math.isnan(lower) or math.isnan(upper) or lower > upper:
        raise ValueError("invalid truncation interval")
    kept = [x for x in xs if lower <= x <= upper]
    if not kept:
        raise ValueError("truncation leaves zero probability mass")
    return kept, len(kept) / len(xs)


def wilson_interval(successes: int, trials: int, *, z: float = 1.959963984540054) -> tuple[float, float]:
    """Wilson score interval for Bernoulli success probability (95% with default z)."""
    if trials <= 0 or not 0 <= successes <= trials or not math.isfinite(z) or z <= 0:
        raise ValueError("invalid Wilson inputs")
    p = successes / trials
    d = 1 + z*z/trials
    center = (p + z*z/(2*trials)) / d
    half = z * math.sqrt(p*(1-p)/trials + z*z/(4*trials*trials)) / d
    return max(0., center-half), min(1., center+half)


@dataclass(frozen=True)
class ContextEdges:
    """Coverage of the oldest/newest k chronological messages, by message count.

    ``selected`` indexes are 0-based positions in the original history.
    Use only after authorization/pinning has already been enforced by the engine.
    """
    head_coverage: float
    tail_coverage: float
    interior_coverage: float
    total_coverage: float
    edge_imbalance: float


def context_edges(total: int, selected: Sequence[int], *, k: int = 3) -> ContextEdges:
    if total <= 0 or k <= 0 or any(not isinstance(i, int) or i < 0 or i >= total for i in selected):
        raise ValueError("invalid total, selected index, or edge width")
    ids = set(selected)
    width = min(k, total)
    head = set(range(width))
    tail = set(range(total-width, total))
    interior = set(range(total)) - (head | tail)
    h = len(ids & head) / len(head)
    t = len(ids & tail) / len(tail)
    inside = len(ids & interior) / len(interior) if interior else 1.0
    return ContextEdges(h, t, inside, len(ids)/total, abs(h-t))
