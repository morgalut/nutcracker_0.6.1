"""Configure and apply the local tokenizer and its calibration."""
from __future__ import annotations

import math
from typing import Callable, Optional

from .. import _core
from ..errors import InvalidEntryError, translate
from ..profiles import ModelProfile
from .core_gateway import call as _call


TokenCounter = Callable[[str], int]
TokenizerSpec = tuple[str, float, bool]


def tokenizer_spec(
    profile: ModelProfile,
    token_counter: Optional[TokenCounter],
    tokenizer: Optional[str],
    tokenizer_scale: float,
) -> Optional[TokenizerSpec]:
    if token_counter is not None and tokenizer not in (None, "auto"):
        raise InvalidEntryError("INVALID_ENTRY", "pass either tokenizer or token_counter, not both")
    spec = None
    if token_counter is None and tokenizer is not None:
        if tokenizer == "auto":
            spec = (profile.tokenizer, 1.0 if profile.tokenizer_exact else profile.token_scale, profile.tokenizer_exact)
        else:
            spec = (tokenizer, tokenizer_scale, True)
        try:
            _core.count_tokens(spec[0], "")  # fail early on an unknown name
        except _core.CoreError as e:
            raise translate(*e.args) from None
    return spec


def count_tokens(
    text: str, tokens: Optional[int], counter: Optional[TokenCounter], spec: Optional[TokenizerSpec]
) -> tuple[Optional[int], bool]:
    if tokens is not None:
        return tokens, False
    if counter is not None:
        n = counter(text)
        if not isinstance(n, int) or n < 0:
            raise InvalidEntryError("INVALID_ENTRY", "token_counter must return a non-negative int")
        return n, False
    if spec is not None:
        name, scale, exact = spec
        n = _call(_core.count_tokens, name, text)
        if scale != 1.0:
            n = math.ceil(n * scale)
        return n, not exact
    return None, False


def calibration_scale(provider_tokens: int, local_tokens: int, margin: float) -> float:
    return min(3.0, max(0.5, provider_tokens / max(1, local_tokens) * margin))
