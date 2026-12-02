"""Translate native engine errors at the Python boundary."""
from __future__ import annotations

from .. import _core
from ..errors import InvalidEntryError, translate


def clean(text: str) -> str:
    """Replace characters that cannot be encoded as UTF-8 (lone surrogates, e.g. from a truncated emoji)."""
    return text.encode("utf-8", "replace").decode("utf-8")


def call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except _core.CoreError as e:
        code, message = e.args
        raise translate(code, message, e) from None
    except UnicodeEncodeError:
        # stored text is never altered silently, so invalid text is refused with a typed, actionable error
        raise InvalidEntryError(
            "INVALID_ENTRY",
            "text contains a lone surrogate (not valid UTF-8), often a truncated emoji from a model or a bad slice; "
            "clean it first, e.g. text.encode('utf-8', 'replace').decode('utf-8')",
        ) from None
