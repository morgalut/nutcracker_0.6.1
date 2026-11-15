"""``range_for(question, now)``: a time range for a question's relative time words, for ``build(time_range=...)``.

LongMemEval's time-aware query expansion asks a strong model for the range (+6.8-11.3% recall on temporal questions;
weak models hallucinate ranges). This module is the offline, deterministic part: common English expressions only.
Anything it does not recognise returns ``None`` (use no range rather than a wrong one), and you can always pass a
range from your own model instead. Ranges are generous on purpose (soft ranking is the default).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

__all__ = ["range_for"]

_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                        "september", "october", "november", "december"], 1)}
_UNITS = {"day": 1, "days": 1, "week": 7, "weeks": 7, "month": 30, "months": 30, "year": 365, "years": 365}
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10, "couple of": 2, "few": 3}


def _day(d: dt.date) -> tuple[dt.datetime, dt.datetime]:
    a = dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc)
    return a, a + dt.timedelta(days=1, seconds=-1)


def range_for(question: str, now: dt.datetime) -> Optional[tuple[int, int]]:
    """(start, end) in Unix seconds, or None. ``now`` is the question's date (naive = UTC)."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    q = " " + question.lower() + " "
    today = now.date()
    span: Optional[tuple[dt.datetime, dt.datetime]] = None
    if " yesterday " in q or " yesterday?" in q:
        span = _day(today - dt.timedelta(days=1))
    elif re.search(r"\btoday\b", q):
        span = _day(today)
    m = re.search(r"\b(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|couple of|few)\s+(day|days|week|weeks|month|months|year|years)\s+ago\b", q)
    if span is None and m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM[m.group(1)]
        days = n * _UNITS[m.group(2)]
        center = today - dt.timedelta(days=days)
        slack = max(1, days // 3)  # "3 weeks ago" is fuzzy
        span = (_day(center - dt.timedelta(days=slack))[0], _day(center + dt.timedelta(days=slack))[1])
    m = re.search(r"\b(?:last|past|previous)\s+(\d+|two|three|four|five|six|seven|eight|nine|ten|few|couple of)?\s*(day|days|week|weeks|month|months|year|years)\b", q)
    if span is None and m:
        n = (int(m.group(1)) if (m.group(1) or "").isdigit() else _NUM.get(m.group(1) or "", 1))
        days = n * _UNITS[m.group(2)]
        span = (_day(today - dt.timedelta(days=days * 2 if n == 1 else days))[0], _day(today)[1])
    m = re.search(r"\bthis\s+(week|month|year)\b", q)
    if span is None and m:
        start = {"week": today - dt.timedelta(days=today.weekday()), "month": today.replace(day=1),
                 "year": today.replace(month=1, day=1)}[m.group(1)]
        span = (_day(start)[0], _day(today)[1])
    m = re.search(r"\b(?:in|during|on|since)\s+(" + "|".join(_MONTHS) + r")\b(?:\s+(\d{1,2})(?:st|nd|rd|th)?)?(?:,?\s+(\d{4}))?", q)
    if span is None and m:
        month = _MONTHS[m.group(1)]
        year = int(m.group(3)) if m.group(3) else (today.year if month <= today.month else today.year - 1)
        if m.group(2):
            d = dt.date(year, month, int(m.group(2)))
            span = (_day(d - dt.timedelta(days=1))[0], _day(d + dt.timedelta(days=1))[1])
        else:
            first = dt.date(year, month, 1)
            nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
            span = (_day(first)[0], _day(nxt - dt.timedelta(days=1))[1])
            if q.find(" since ") >= 0:
                span = (span[0], _day(today)[1])
    if span is None:
        return None
    return int(span[0].timestamp()), int(span[1].timestamp())
