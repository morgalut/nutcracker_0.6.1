"""Exceptions. Every error has a stable ``code`` (safe to match on) and a readable message.
Messages never contain your content."""
from __future__ import annotations

import re


class NutCrackerError(Exception):
    """Base class for every error raised by nutcracker_ai."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class UnknownEntryError(NutCrackerError, KeyError):
    """The entry id does not exist."""

    def __str__(self) -> str:  # KeyError would otherwise repr() the message
        return self.message


class InvalidEntryError(NutCrackerError, ValueError):
    """The entry (or the arguments) break a rule: empty text, bad role/kind, too large, ..."""


class InvalidPolicyError(NutCrackerError, ValueError):
    """The policy is inconsistent (for example reserved_output_tokens >= max_input_tokens)."""


class UntrustedInstructionError(NutCrackerError, ValueError):
    """Untrusted content (tool output, documents) cannot be a system prompt or be pinned."""


class DuplicateToolCallIdError(NutCrackerError, ValueError):
    """A tool call / tool result id was used twice."""


class AlreadyCoveredError(NutCrackerError, ValueError):
    """The entry is already replaced by an active summary."""


class BudgetExceededError(NutCrackerError):
    """Pinned entries plus the most recent ones do not fit the budget.

    ``required_tokens`` and ``available_tokens`` say by how much.
    """

    required_tokens: int | None = None
    available_tokens: int | None = None


class IntegrityError(NutCrackerError):
    """Stored text no longer matches its digest. Treat the session as corrupted."""


class AuditUnavailableError(NutCrackerError):
    """The audit file could not be written, so the change was refused."""


class AuditUncertainError(AuditUnavailableError):
    """The audit file may contain the attempted change and needs reconciliation."""


class StorageError(NutCrackerError):
    """Internal storage failure or a limit was reached."""


class StaleViewError(NutCrackerError):
    """``view.explain()`` was called after the engine built a newer view."""


class UnsupportedConversationError(NutCrackerError, ValueError):
    """The conversation needs provider-private state that Nutcracker does not store (for example Anthropic
    thinking blocks or Gemini thought signatures). It is refused instead of being sent in a form the provider
    would reject or, worse, accept after silently dropping state."""


class RequiredFactMissingError(NutCrackerError):
    """``build(require=[...], strict=True)``: a fact you declared as required is not in the view.
    ``.diagnoses`` holds one :class:`~nutcracker_ai.diagnostics.Diagnosis` per missing fact."""

    diagnoses: tuple = ()


class BadSessionError(NutCrackerError, ValueError):
    """A saved session could not be loaded."""


_BY_CODE = {
    "UNKNOWN_ENTRY": UnknownEntryError,
    "INVALID_ENTRY": InvalidEntryError,
    "EMPTY_CONTENT": InvalidEntryError,
    "CONTENT_TOO_LARGE": InvalidEntryError,
    "INVALID_POLICY": InvalidPolicyError,
    "UNTRUSTED_INSTRUCTION": UntrustedInstructionError,
    "DUPLICATE_TOOL_CALL_ID": DuplicateToolCallIdError,
    "ALREADY_COVERED": AlreadyCoveredError,
    "BUDGET_EXCEEDED": BudgetExceededError,
    "INTEGRITY": IntegrityError,
    "AUDIT_UNAVAILABLE": AuditUnavailableError,
    "AUDIT_UNCERTAIN": AuditUncertainError,
    "STORAGE": StorageError,
    "BAD_SESSION": BadSessionError,
    "UNSUPPORTED_CONVERSATION": UnsupportedConversationError,
    "REQUIRED_FACT_MISSING": RequiredFactMissingError,
}


def translate(code: str, message: str, source: object = None) -> NutCrackerError:
    """Map a core error to a typed exception. ``source`` is the raw core error: a failed ``add_many`` carries
    ``committed`` (ids already stored) and ``failed_index``, copied onto the result so a retry can resume."""
    exc = _BY_CODE.get(code, NutCrackerError)(code, message)
    if source is not None and hasattr(source, "committed"):
        exc.committed = list(source.committed)  # type: ignore[attr-defined]
        exc.failed_index = int(source.failed_index)  # type: ignore[attr-defined]
    if isinstance(exc, BudgetExceededError):
        m = re.search(r"need (\d+) tokens but only (\d+)", message)
        if m:
            exc.required_tokens, exc.available_tokens = int(m.group(1)), int(m.group(2))
    return exc
