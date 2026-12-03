"""Provider count results and budget tightening shared by both facades."""
from __future__ import annotations

import dataclasses
from typing import Optional

from ..errors import BudgetExceededError
from ..types import CheckResult, Policy, View


def check_result(view: View, actual: int) -> CheckResult:
    report = view.report
    available = report.available_input_tokens
    return CheckResult(report.tokens_in_view, actual, available, actual <= available)


def apply_budget_check(view: View, result: CheckResult, target: int) -> CheckResult:
    result = dataclasses.replace(result, available_tokens=target, fits=result.actual_tokens <= target)
    view.check = result
    return result


def tighten_policy(
    policy: Policy, view: View, result: CheckResult, target: int, headroom: float
) -> Optional[Policy]:
    tight = int(view.report.tokens_in_view * (target / max(1, result.actual_tokens)) * (1.0 - headroom))
    if tight < 1:
        return None
    return dataclasses.replace(policy, max_input_tokens=tight + policy.reserved_output_tokens)


def budget_error(result: CheckResult, max_rounds: int) -> BudgetExceededError:
    return BudgetExceededError(
        "BUDGET_EXCEEDED",
        f"provider counts {result.actual_tokens} tokens but only {result.available_tokens} are available "
        f"after {max_rounds} rebuilds",
    )
