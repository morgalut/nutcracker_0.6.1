"""Token counters: ready-made ``f(text) -> int`` functions to pass as ``NutCracker(token_counter=...)``.

Which one to use
----------------
=============================  ==========================  ===========  =========================================
Counter                        Exact for                   Needs        Notes
=============================  ==========================  ===========  =========================================
``builtin(encoding)``          OpenAI models               nothing      Rust ``tiktoken-rs``; offline; very fast
``tiktoken_package(name)``     OpenAI models               tiktoken     Downloads its vocabulary on first use
``huggingface(path)``          the model that tokenizer    tokenizers   Local ``tokenizer.json`` file
``anthropic(client, model)``   Claude                      anthropic    One network call per text; rate limited
``gemini(client, model)``      Gemini                      google-genai One network call per text
=============================  ==========================  ===========  =========================================

For providers without an offline tokenizer, count approximately with ``builtin(..., scale=1.25)`` while
building, then check the final view with :func:`nutcracker_ai.providers.anthropic_count` (or the Gemini
equivalent) before sending. Anthropic documents that models from Claude 4.7 on produce roughly 30% more
tokens than earlier ones for the same text, so always count against the model you will call.

The network-backed counters (``anthropic``, ``gemini``) are written against the SDKs' documented
methods and unit-tested with fakes; they have **not** been run against the live services.
"""
from __future__ import annotations

from typing import Any, Callable

from . import _core
from .errors import InvalidEntryError, translate

TokenCounter = Callable[[str], int]


def scaled(counter: TokenCounter, factor: float) -> TokenCounter:
    """Multiply a counter's result (rounding up). Use to cover a known tokenizer mismatch."""
    if factor <= 0:
        raise InvalidEntryError("INVALID_ENTRY", "scale factor must be positive")

    def count(text: str) -> int:
        n = counter(text)
        return int(-(-n * factor // 1))

    return count


def builtin(encoding: str = "o200k_base", *, scale: float = 1.0) -> TokenCounter:
    """Exact OpenAI token counts from the Rust core, offline. ``encoding`` may also be a model name."""
    try:
        _core.count_tokens(encoding, "")  # fail early on unknown names
    except _core.CoreError as e:
        raise translate(*e.args) from None

    def count(text: str) -> int:
        return _core.count_tokens(encoding, text)

    return count if scale == 1.0 else scaled(count, scale)


def tiktoken_package(encoding_or_model: str = "o200k_base") -> TokenCounter:
    """Counts with the Python ``tiktoken`` package (needs network on first use to fetch vocabularies)."""
    try:
        import tiktoken
    except ImportError as e:  # pragma: no cover
        raise ImportError("pip install tiktoken, or use nutcracker_ai.counters.builtin()") from e
    try:
        enc = tiktoken.get_encoding(encoding_or_model)
    except ValueError:
        enc = tiktoken.encoding_for_model(encoding_or_model)
    return lambda text: len(enc.encode(text, disallowed_special=()))


def huggingface(tokenizer_file: str) -> TokenCounter:
    """Counts with a Hugging Face ``tokenizers`` tokenizer loaded from a local ``tokenizer.json``."""
    try:
        from tokenizers import Tokenizer
    except ImportError as e:  # pragma: no cover
        raise ImportError("pip install tokenizers") from e
    tok = Tokenizer.from_file(tokenizer_file)
    return lambda text: len(tok.encode(text, add_special_tokens=False).ids)


def anthropic(client: Any, model: str) -> TokenCounter:
    """Counts with Anthropic's token-counting endpoint (free, but one request per call; see rate limits).

    A request has a small fixed overhead, which is measured once and subtracted.
    """
    def raw(text: str) -> int:
        return client.messages.count_tokens(
            model=model, messages=[{"role": "user", "content": text}]
        ).input_tokens

    baseline: list[int] = []

    def count(text: str) -> int:
        if not baseline:
            baseline.append(raw("."))
        return max(1, raw(text) - baseline[0] + 1)

    return count


def gemini(client: Any, model: str) -> TokenCounter:
    """Counts with the Gemini ``count_tokens`` call (``google-genai`` client)."""
    return lambda text: client.models.count_tokens(model=model, contents=text).total_tokens


def for_profile(profile: Any, client: Any) -> TokenCounter:
    """The provider-exact counter for a :class:`~nutcracker_ai.profiles.ModelProfile` (network, one call per text)."""
    if profile.provider == "anthropic":
        return anthropic(client, profile.id)
    if profile.provider == "google":
        return gemini(client, profile.id)
    raise InvalidEntryError("INVALID_ENTRY", f"no counting endpoint for provider {profile.provider!r}; use counters.builtin()")
