"""Plain, immutable data objects. Nothing here talks to the engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

@dataclass(frozen=True)
class ClearToolResults:
    """When and how old tool results are replaced by a placeholder (they stay restorable)."""

    keep_last: int = 3  #: newest N tool results are always kept in full
    clear_at_least_tokens: int = 0  #: skip clearing unless it saves at least this much (protects prompt caches)
    trigger_tokens: Optional[int] = None  #: start clearing above this size (default: the whole budget)
    exclude_tools: tuple[str, ...] = ()  #: results of these tools are never cleared
    clear_inputs: bool = True  #: also clear the ARGUMENTS of the call that produced a cleared result (often the bulk)
    gist_chars: int = 96  #: placeholders say how the cleared entry began (first line), so the right one can be restored; 0 = off
    outcome_chars: int = 0  #: placeholders also say how a cleared RESULT ended (first error line + last lines); 0 = off
    clear_down_to: float = 0.7  #: clear oldest first, stop at this fraction of the trigger (0 = clear everything eligible)


@dataclass(frozen=True)
class Policy:
    max_input_tokens: int = 8_000
    reserved_output_tokens: int = 1_024
    per_message_overhead_tokens: int = 4
    keep_recent: int = 4  #: newest N entries are never cleared or dropped
    clear_tool_results: Optional[ClearToolResults] = field(default_factory=ClearToolResults)
    wrap_untrusted: bool = True
    dedupe_documents: bool = True  #: leave out documents identical to an earlier one
    wrap_label: str = "untrusted"  #: tag around untrusted content; "data" separates without casting doubt on facts
    keep_recent_max_tokens: Optional[int] = None  #: cap on what keep_recent may force in (newest entry always kept)

    def to_dict(self) -> dict[str, Any]:
        c = self.clear_tool_results
        return {
            "max_input_tokens": self.max_input_tokens,
            "reserved_output_tokens": self.reserved_output_tokens,
            "per_message_overhead_tokens": self.per_message_overhead_tokens,
            "keep_recent": self.keep_recent,
            "wrap_untrusted": self.wrap_untrusted,
            "dedupe_documents": self.dedupe_documents,
            "wrap_label": self.wrap_label,
            "keep_recent_max_tokens": self.keep_recent_max_tokens,
            "clear_tool_results": None
            if c is None
            else {
                "keep_last": c.keep_last,
                "clear_at_least_tokens": c.clear_at_least_tokens,
                "trigger_tokens": c.trigger_tokens,
                "exclude_tools": list(c.exclude_tools),
                "clear_inputs": c.clear_inputs,
                "clear_down_to_percent": round(c.clear_down_to * 100),
                "gist_chars": c.gist_chars,
                "outcome_chars": c.outcome_chars,
            },
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Policy":
        c = d.get("clear_tool_results")
        return cls(
            max_input_tokens=d["max_input_tokens"],
            reserved_output_tokens=d["reserved_output_tokens"],
            per_message_overhead_tokens=d["per_message_overhead_tokens"],
            keep_recent=d["keep_recent"],
            wrap_untrusted=d["wrap_untrusted"],
            dedupe_documents=d.get("dedupe_documents", True),
            wrap_label=d.get("wrap_label", "untrusted"),
            keep_recent_max_tokens=d.get("keep_recent_max_tokens"),
            clear_tool_results=None
            if c is None
            else ClearToolResults(
                keep_last=c["keep_last"],
                clear_at_least_tokens=c["clear_at_least_tokens"],
                trigger_tokens=c["trigger_tokens"],
                exclude_tools=tuple(c["exclude_tools"]),
                clear_inputs=c.get("clear_inputs", True),
                clear_down_to=c.get("clear_down_to_percent", 70) / 100,
                gist_chars=c.get("gist_chars", 96),
                outcome_chars=c.get("outcome_chars", 0),
            ),
        )


@dataclass(frozen=True)
class Entry:
    """One stored entry (metadata only; use ``engine.restore(id)`` for the text)."""

    id: int
    role: str
    kind: str
    trust: str
    pinned: bool
    importance: int
    tokens: int
    exact_tokens: bool
    tool_name: Optional[str]
    tool_call_id: Optional[str]
    revisions: int
    quarantined: Optional[str]
    derived_from: tuple[int, ...]
    covers: tuple[int, ...]
    content_digest: str
    repetitive: bool = False  #: large and highly repetitive; consider compact()
    opaque: bool = False  #: long random-looking blob (base64, encrypted); review if untrusted
    superseded_by: Optional[int] = None  #: a later entry that replaces this one (see ``supersede``)
    timestamp: Optional[int] = None  #: effective time (Unix seconds)
    version_key: Optional[str] = None  #: entries sharing it state the same changing fact; the newest wins
    keys: int = 0  #: number of extra search keys (never sent to the model)

    @classmethod
    def _from(cls, d: dict[str, Any]) -> "Entry":
        d = dict(d)
        d["derived_from"] = tuple(d["derived_from"])
        d["covers"] = tuple(d["covers"])
        return cls(**d)


@dataclass(frozen=True)
class Version:
    revision: int
    digest: str


@dataclass(frozen=True)
class ViewItem:
    id: int
    role: str
    kind: str
    state: str  #: "full", "cleared" or "summary"
    trust: str
    pinned: bool
    tokens: int
    content: str  #: the exact text to send
    tool_name: Optional[str]
    tool_call_id: Optional[str]
    timestamp: Optional[int] = None  #: effective time (Unix seconds): own, or inherited from an earlier dated entry


@dataclass(frozen=True)
class FocusReport:
    """How well a focused view covers the task (``build(task=...)`` only). Low ``coverage`` = the answer may not be
    in the context: search, ask, or say you do not know."""

    terms_in_history: int
    terms_in_view: int
    coverage: float
    strong_in_view: int
    strong_in_history: int


@dataclass(frozen=True)
class Excluded:
    id: int
    role: str
    kind: str
    tokens: int
    reason: str
    detail: dict[str, Any]

    @property
    def restorable(self) -> bool:
        return True


@dataclass(frozen=True)
class Report:
    max_input_tokens: int
    reserved_output_tokens: int
    available_input_tokens: int
    tokens_full: int  #: everything ever added, in full
    tokens_in_view: int
    tokens_saved: int
    remaining_tokens: int
    entries_total: int
    entries_in_view: int
    entries_excluded: int
    reused_prefix_tokens: int  #: leading tokens identical to the previous build (prompt-cache friendly)
    reused_prefix_items: int  #: how many leading items that is
    clearing: dict[str, Any]
    estimate_only: bool
    view_digest: str
    warnings: tuple[str, ...]
    focus: Optional["FocusReport"] = None  #: only for build(task=..., query=...)


_CODES = {
    "budget": "BUDGET",
    "quarantined": "QUARANTINED",
    "derived_from_quarantined": "DERIVED_FROM_QUARANTINED",
    "covered_by_summary": "COVERED_BY_SUMMARY",
    "orphaned_tool_pair": "ORPHANED_TOOL_PAIR",
    "duplicate": "DUPLICATE",
    "not_relevant": "NOT_RELEVANT",
}


class View:
    """What to send to the model, and a full account of what was left out and why.

    Built lazily: a 100,000-entry session produces a view with ~100,000 ``excluded`` rows, but you only pay
    for converting them to objects if you read ``excluded``. ``messages``, ``system`` and ``report`` are cheap.
    """

    __slots__ = ("_raw", "_explain", "_items", "_excluded", "_report", "_text", "alerts", "diagnoses", "check")

    def __init__(self, raw: dict[str, Any], explain: Callable[[], str], text: Optional[str] = None) -> None:
        self._raw = raw
        self._explain = explain
        self._items: Optional[tuple[ViewItem, ...]] = None
        self._excluded: Optional[tuple[Excluded, ...]] = None
        self._report: Optional[Report] = None
        self._text: Optional[str] = text
        self.alerts: tuple = ()  #: structured alerts raised by build() (see nutcracker_ai.diagnostics)
        self.diagnoses: tuple = ()  #: why_missing results for the facts passed as ``require=``
        self.check: Optional["CheckResult"] = None  #: set by build_checked()

    @property
    def report(self) -> Report:
        if self._report is None:
            r = dict(self._raw["report"])
            r["warnings"] = tuple(r["warnings"])
            if r.get("focus") is not None:
                r["focus"] = FocusReport(**r["focus"])
            self._report = Report(**r)
        return self._report

    @property
    def items(self) -> tuple[ViewItem, ...]:
        if self._items is None:
            self._items = tuple(ViewItem(**i) for i in self._raw["items"])
        return self._items

    def excluded_ids(self, reason: str) -> tuple[int, ...]:
        return tuple(e.id for e in self.excluded if e.reason == reason)

    @property
    def excluded(self) -> tuple[Excluded, ...]:
        if self._excluded is not None:
            return self._excluded

        raw = self._raw["excluded"]
        if not isinstance(raw, dict):
            raise TypeError("Native excluded payload must be a columnar dictionary")

        keys = ("id", "role", "kind", "tokens", "reason")
        columns = [raw[k] for k in keys]

        if any(not isinstance(col, list) for col in columns):
            raise TypeError("Excluded columns must be lists")

        count = len(columns[0])
        if any(len(col) != count for col in columns):
            raise ValueError("Excluded columns have inconsistent lengths")

        reason_types = self._raw["reason_types"]
        if not isinstance(reason_types, list):
            raise TypeError("reason_types must be a list")

        details = {}
        for pair in raw["detail"]:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("Malformed exclusion detail pair")

            index, detail = pair

            if type(index) is not int or not 0 <= index < count:
                raise ValueError("Invalid exclusion detail row index")

            if not isinstance(detail, dict) or index in details:
                raise ValueError("Invalid or duplicate exclusion detail")

            details[index] = detail

        result = []

        for i, (entry_id, role, kind, tokens, code) in enumerate(zip(*columns)):
            if type(code) is not int or not 0 <= code < len(reason_types):
                raise ValueError(
                    f"Invalid exclusion reason code at row {i}: {code!r}"
                )

            reason_type = reason_types[code]

            if not isinstance(reason_type, str) or reason_type not in _CODES:
                raise ValueError(
                    f"Unknown exclusion reason at row {i}: {reason_type!r}"
                )

            result.append(
                Excluded(
                    id=entry_id,
                    role=role,
                    kind=kind,
                    tokens=tokens,
                    reason=_CODES[reason_type],
                    detail=details.get(i, {}).copy(),
                )
            )

        self._excluded = tuple(result)
        return self._excluded

    @property
    def messages(self) -> list[dict[str, Any]]:
        """Provider-neutral chat messages: ``{"role", "content"}``.

        Tool results have role ``"tool"`` and also carry ``tool_call_id`` and ``name``. For a real request
        use ``NutCracker.request(view)`` or ``nutcracker_ai.providers``, which build valid tool-call blocks.
        """
        out: list[dict[str, Any]] = []
        for i in self._raw["items"]:
            m: dict[str, Any] = {"role": i["role"], "content": i["content"]}
            if i["kind"] in ("tool_call", "tool_result"):
                m["tool_call_id"] = i["tool_call_id"]
                if i["tool_name"]:
                    m["name"] = i["tool_name"]
            out.append(m)
        return out

    @property
    def system(self) -> str:
        """All system entries joined, for APIs that take the system prompt separately."""
        return "\n\n".join(i["content"] for i in self._raw["items"] if i["role"] == "system")

    @property
    def non_system_messages(self) -> list[dict[str, Any]]:
        return [m for m in self.messages if m["role"] != "system"]

    def explain(self) -> str:
        """A readable table of what is in the view and why (at most 200 rows per section; never any
        message content). Must be called before the engine is built again."""
        if self._text is None:
            self._text = self._explain()
        return self._text

    def __str__(self) -> str:
        return self.explain()

    def __repr__(self) -> str:
        report = self._raw["report"]

        excluded = self._raw["excluded"]

        if isinstance(excluded, dict):
            count = len(excluded["id"])
        else:
            count = len(excluded)

        return (
            f"View("
            f"items={len(self._raw['items'])}, "
            f"excluded={count}, "
            f"tokens={report['tokens_in_view']}/"
            f"{report['available_input_tokens']}"
            f")"
        )


@dataclass(frozen=True)
class CheckResult:
    """Estimate versus the provider's own count for the same request."""

    estimated_tokens: int  #: what Nutcracker counted (``report.tokens_in_view``)
    actual_tokens: int  #: what the provider's counting endpoint says
    available_tokens: int
    fits: bool  #: ``actual_tokens <= available_tokens``

    @property
    def ratio(self) -> float:
        """actual / estimated: above 1 means the estimate was optimistic."""
        return self.actual_tokens / max(1, self.estimated_tokens)


@dataclass(frozen=True)
class SearchHit:
    """One result of :meth:`NutCracker.search`."""

    id: int
    kind: str
    role: str
    tool_name: Optional[str]
    score: float
    channels: tuple  # which rankers found it, with their rank: ("keywords#1", "cosine#2", "graph#4")
    snippet: str
