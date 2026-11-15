"""Optional content signals, including information entropy, used safely.

Why this module is careful: character-level Shannon entropy is *not* a relevance score. Measured on
sample texts it scores random base64 (5.5 bits/char) and an injected payload (5.5) above a real fact (4.2)
and a system prompt (4.2). Using it to rank or evict content would favour junk and attacks. So:

* :func:`entropy_importance` only ever raises the importance of **trusted** text, by a small bounded
  amount, and never above ``max_bonus``. Untrusted text always gets 0.
* The engine itself uses entropy only to *flag* suspicious opaque blobs in untrusted content (a warning).

Everything here is opt-in: pass the result as ``importance=`` yourself.
"""
from __future__ import annotations

import math
import zlib
from collections import Counter


def char_entropy(text: str) -> float:
    """Shannon entropy in bits per character."""
    if not text:
        return 0.0
    n = len(text)
    return -sum(c / n * math.log2(c / n) for c in Counter(text).values())


def compressibility(text: str) -> float:
    """Original size divided by DEFLATE size. High = repetitive boilerplate; ~1 = dense or random."""
    raw = text.encode("utf-8")
    return len(raw) / max(1, len(zlib.compress(raw, 1))) if raw else 1.0


def entropy_importance(text: str, *, trusted: bool, max_bonus: int = 2) -> int:
    """A small importance bonus for trusted, information-dense prose; always 0 for untrusted text.

    Dense prose (about 4-4.5 bits/char, not repetitive) earns up to ``max_bonus``; repetitive text and
    text with very high entropy (looks encoded) earn 0.
    """
    if not trusted or len(text) < 40:
        return 0
    h, c = char_entropy(text), compressibility(text)
    if c >= 4 or h >= 5.0 or h < 3.0:
        return 0
    return min(max_bonus, round((h - 3.0) / 2.0 * max_bonus + 0.5))
