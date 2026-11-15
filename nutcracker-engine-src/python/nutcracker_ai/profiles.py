"""Model profiles: what is known about each AI model that matters for context management.

A profile answers: how big is the window, how much can be output, how small a prompt can be cached, how
should tokens be counted, and which provider's request shape applies. ``NutCracker(model="...")`` uses it
to choose defaults; ``NutCracker.request(view)`` uses it to build the right request.

Data below is a snapshot of provider documentation read on 2026-10-27 (see
``docs/research/libraries-and-provider-allowances.md``). Provider limits change: override any value with
:func:`register` or pass your own :class:`ModelProfile`. Lookup is by longest matching id prefix, so dated
ids such as ``claude-sonnet-5-5-20261001`` resolve to ``claude-sonnet-5-5``.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Union

from .errors import InvalidPolicyError


@dataclass(frozen=True)
class ModelProfile:
    id: str
    provider: str  #: "anthropic" | "google" | "openai"
    context_window: Optional[int]  #: input window in tokens; None = unknown, you must set max_input_tokens
    max_output_tokens: Optional[int]
    min_cache_tokens: int  #: smallest prompt the provider will cache
    tokenizer: str = "o200k_base"  #: built-in encoding used for counting
    #: True only when ``tokenizer`` is this model's real tokenizer. Otherwise counts are approximations.
    tokenizer_exact: bool = False
    #: Multiplier applied to approximate counts. A safety margin, NOT a measured ratio: run
    #: ``NutCracker.calibrate(client)`` to measure the real one for your content.
    token_scale: float = 1.25
    cache_read_multiplier: Optional[float] = None  #: price of a cache read relative to normal input
    cache_write_multiplier: Optional[float] = None  #: price of a 5-minute cache write
    notes: str = ""
    #: Date (ISO) the numbers were read from provider documentation. Used to warn when they may be stale.
    as_of: str = "2026-10-27"
    #: Where the numbers came from. "provider docs" means read, not exercised against the live API.
    source: str = "provider documentation, read not exercised"
    #: True only if these numbers were confirmed against the live API (see ``tests/live``). Nothing built in is.
    verified: bool = False
    #: Set when the id was resolved by prefix (a dated or suffixed id): the registered id it matched.
    matched_from: Optional[str] = None


_CLAUDE_NOTE = (
    "1M window, 128k max output. Thinking blocks must be returned unmodified with tool results (not stored by "
    "Nutcracker). Newer Claude tokenizers give ~30% more tokens than older Claude models; count against the "
    "target model."
)


def _claude(id: str, cache_min: int = 512, read: float = 0.1) -> ModelProfile:
    return ModelProfile(
        id=id, provider="anthropic", context_window=1_000_000, max_output_tokens=128_000,
        min_cache_tokens=cache_min, cache_read_multiplier=read, cache_write_multiplier=1.25, notes=_CLAUDE_NOTE,
    )


def _gemini(id: str, cache_min: int, note: str = "") -> ModelProfile:
    return ModelProfile(
        id=id, provider="google", context_window=1_048_576, max_output_tokens=65_536,
        min_cache_tokens=cache_min, notes="Implicit caching on by default; cached count in usage.total_cached_tokens. " + note,
    )


_REGISTRY: dict[str, ModelProfile] = {}


def register(profile: ModelProfile) -> ModelProfile:
    """Add or replace a profile (keyed by id prefix)."""
    _REGISTRY[profile.id] = profile
    return profile


for _p in (
    _claude("claude-fable-5-1", read=0.025),
    _claude("claude-fable-5"),
    _claude("claude-opus-5-5", read=0.05),
    _claude("claude-opus-5"),
    _claude("claude-sonnet-5-5", read=0.05),
    _claude("claude-sonnet-5", cache_min=1024),
    _claude("claude-haiku-5-5"),
    _gemini("gemini-2.5", 2048),
    _gemini("gemini-3", 4096, "Explicit caches exist for Gemini 3/2.5 via generateContent."),
    _gemini("gemini-4", 4096, "Input, thinking and output share one window; the full previous request is cached only if the new one adds >=2,050 tokens."),
    ModelProfile(
        id="gpt", provider="openai", context_window=None, max_output_tokens=None, min_cache_tokens=1024,
        tokenizer_exact=True, token_scale=1.0,
        notes="Window not researched: pass max_input_tokens. Cache minimum is from a third-party description of OpenAI.",
    ),
):
    register(_p)

DEFAULT_MODEL = "claude-sonnet-5-5"


def known() -> list[str]:
    return sorted(_REGISTRY)


def get(model: Union[str, ModelProfile, None]) -> ModelProfile:
    """Resolve a model id (or pass a profile through). Raises if nothing matches."""
    if isinstance(model, ModelProfile):
        return model
    name = DEFAULT_MODEL if model is None else model
    best = None
    for key in _REGISTRY:
        # whole-segment match: "claude-sonnet-5-5-2026" matches "claude-sonnet-5-5", "claude-sonnet-50" does not
        if (name == key or (name.startswith(key) and name[len(key)] in "-@:_")) and (best is None or len(key) > len(best)):
            best = key
    if best is None:
        raise InvalidPolicyError(
            "INVALID_POLICY",
            f"no profile for model {name!r}. Known prefixes: {', '.join(known())}. "
            "Pass a ModelProfile or call profiles.register(...).",
        )
    return replace(_REGISTRY[best], id=name, matched_from=best) if name != best else _REGISTRY[best]


def age_days(profile: ModelProfile, today: Optional[str] = None) -> int:
    """Days between the profile's ``as_of`` date and ``today`` (ISO date; default: the system date)."""
    from datetime import date

    now = date.fromisoformat(today) if today else date.today()
    return (now - date.fromisoformat(profile.as_of)).days


STALE_AFTER_DAYS = 90
