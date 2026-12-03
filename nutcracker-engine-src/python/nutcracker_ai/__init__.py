"""Nutcracker: manage large LLM contexts without losing information or letting bad content spread.

Quick start (Claude is the default model; Gemini is built in too)::

    from nutcracker_ai import NutCracker

    ctx = NutCracker(max_input_tokens=200_000)       # model="claude-sonnet-5-5"
    ctx.system("You are a careful research assistant.")
    ctx.user("Summarize the report.")
    view = ctx.build()
    # client.messages.create(model=ctx.profile.id, max_tokens=1024, **ctx.request(view))

Asyncio programs use ``AsyncNutCracker`` (same methods; slow ones are awaitable).
"""
try:
    from . import _core
except ImportError as exc:  # running from a source checkout without the compiled Rust extension
    raise ImportError(
        "nutcracker_ai._core (the compiled Rust extension) is missing. Install a wheel (pip install nutcracker-ai) "
        "or, in a source checkout, build it first: pip install maturin && maturin develop --release"
    ) from exc
from . import counters, diagnostics, profiles, providers, signals, summarizers
from .aio import AsyncNutCracker
from .engine import ContextEngine, NutCracker
from .diagnostics import Alert, Diagnosis, Finding
from .errors import (
    AlreadyCoveredError,
    AuditUnavailableError,
    AuditUncertainError,
    BadSessionError,
    BudgetExceededError,
    DuplicateToolCallIdError,
    IntegrityError,
    InvalidEntryError,
    InvalidPolicyError,
    NutCrackerError,
    RequiredFactMissingError,
    StaleViewError,
    StorageError,
    UnknownEntryError,
    UnsupportedConversationError,
    UntrustedInstructionError,
)
from .outputs.runtime import CaptureResult, NutcrackerRuntime
from .profiles import ModelProfile
from .types import CheckResult, ClearToolResults, Entry, Excluded, Policy, Report, SearchHit, Version, View, ViewItem

estimate_tokens = _core.estimate_tokens
__version__ = _core.__version__  # single source of truth: the Cargo version, checked against pyproject by tools/release_gate.py

__all__ = [
    "NutcrackerRuntime", "CaptureResult", "NutCracker", "AsyncNutCracker", "ContextEngine", "ModelProfile", "Policy", "ClearToolResults", "View",
    "ViewItem", "SearchHit", "Excluded", "Report", "Entry", "Version", "CheckResult", "estimate_tokens", "counters",
    "profiles", "providers", "signals", "summarizers", "NutCrackerError", "UnknownEntryError",
    "InvalidEntryError", "InvalidPolicyError", "UntrustedInstructionError", "DuplicateToolCallIdError",
    "AlreadyCoveredError", "BudgetExceededError", "IntegrityError", "AuditUnavailableError", "AuditUncertainError", "StorageError",
    "BadSessionError", "StaleViewError", "UnsupportedConversationError", "RequiredFactMissingError",
    "Alert", "Diagnosis", "Finding", "diagnostics", "__version__",
]
