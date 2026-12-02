"""Construct the default engine policy from facade options."""
from __future__ import annotations

from typing import Optional, Union

from ..errors import InvalidEntryError
from ..profiles import ModelProfile
from ..types import ClearToolResults, Policy


def default_policy(
    profile: ModelProfile,
    max_input_tokens: Optional[int],
    fixed_overhead_tokens: int,
    reserved_output_tokens: Optional[int],
    per_message_overhead_tokens: int,
    keep_recent: int,
    clear_tool_results: Union[ClearToolResults, bool, None],
    wrap_untrusted: bool,
    dedupe_documents: bool,
    wrap_label: str,
    keep_recent_max_tokens: Optional[int],
) -> Policy:
    window = max_input_tokens or profile.context_window
    if window is not None:
        window -= fixed_overhead_tokens
    if window is None or window <= 0:
        raise InvalidEntryError(
            "INVALID_POLICY", f"model {profile.id!r} has no known window: pass max_input_tokens"
        )
    if reserved_output_tokens is None:
        reserved_output_tokens = min(4_096, window // 4)
    if clear_tool_results is True:
        clear = ClearToolResults()
    elif clear_tool_results in (False, None):
        clear = None
    else:
        clear = clear_tool_results
    return Policy(
        max_input_tokens=window,
        reserved_output_tokens=reserved_output_tokens,
        per_message_overhead_tokens=per_message_overhead_tokens,
        keep_recent=keep_recent,
        clear_tool_results=clear,
        wrap_untrusted=wrap_untrusted,
        dedupe_documents=dedupe_documents,
        wrap_label=wrap_label,
        keep_recent_max_tokens=keep_recent_max_tokens,
    )
