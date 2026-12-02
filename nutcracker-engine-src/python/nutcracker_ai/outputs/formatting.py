"""Summarize or compare stored tool output for display."""
from __future__ import annotations

import json
import re
from typing import Optional


def _clip(line: str, width: int) -> str:
    return line if len(line) <= width else line[: width - 1] + "…"


HIGH_RE = re.compile(
    r"(error|exception|traceback|fatal|panic|critical|fail(ed|ure|s)?\b|segfault|denied|timeout|timed out"
    r"|status[=: ]5\d\d|\bHTTP/\S+ 5\d\d|assert)",
    re.IGNORECASE,
)
LOW_RE = re.compile(r"(warn(ing)?|deprecat|retry|retrying|not found|undefined|skipp?ed)", re.IGNORECASE)
_HEX = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{6,}\b", re.IGNORECASE)
_NUM = re.compile(r"\d+")


def template(line: str) -> str:
    """Line shape: ids and numbers replaced, so 10,000 similar lines collapse into one."""
    return _NUM.sub("#", _HEX.sub("<id>", line.strip()))


CONTEXT_AFTER = 3


def _signal_section(lines: list[str], lo: int, hi: int, limit: int, width: int) -> list[str]:
    groups: dict[tuple[int, str], list] = {}
    for i in range(lo, hi):
        l = lines[i]
        sev = 0 if HIGH_RE.search(l) else 1 if LOW_RE.search(l) else None
        if sev is None:
            continue
        g = groups.setdefault((sev, template(l)), [i, l, 0])
        g[2] += 1
    if not groups:
        return []
    ranked = sorted(groups.items(), key=lambda kv: (kv[0][0], kv[1][2], kv[1][0]))  # errors first, rare first
    out = ["--- error/warning lines from the middle (%d distinct shapes; rarest first; xN = similar lines) ---" % len(groups)]
    for (sev, _), (i, l, n) in ranked[:limit]:
        tag = "ERR" if sev == 0 else "warn"
        out.append("L%d %s%s: %s" % (i + 1, tag, "" if n == 1 else " x%d" % n, _clip(l, width)))
        if sev == 0 and n == 1:  # a unique error: its next lines usually carry the cause (traceback, detail)
            for j in range(i + 1, min(i + 1 + CONTEXT_AFTER, hi)):
                if lines[j].strip():
                    out.append("    | L%d: %s" % (j + 1, _clip(lines[j], width)))
    if len(ranked) > limit:
        out.append("(%d more shapes not shown)" % (len(ranked) - limit))
    return out


def _shape_section(lines: list[str], top: int, width: int) -> list[str]:
    counts: dict[str, list] = {}
    for i, l in enumerate(lines):
        if l.strip():
            c = counts.setdefault(template(l), [0, i])
            c[0] += 1
    common = sorted(counts.items(), key=lambda kv: -kv[1][0])[:top]
    if not common or common[0][1][0] < 3:
        return []
    out = ["--- most common line shapes (# = number, <id> = id) ---"]
    out += ["x%d  %s   (e.g. L%d)" % (n, _clip(t, width), i + 1) for t, (n, i) in common]
    return out


def _json_gist(data, width: int) -> str:
    """Structure, sizes, one sample record and value distributions instead of the first/last lines."""
    out = ["--- JSON summary ---"]

    def walk(node, path, depth):
        if depth > 3:
            return
        if isinstance(node, dict):
            out.append("%s: object with keys %s" % (path or "$", _clip(", ".join(map(str, node.keys())), width)))
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    walk(v, f"{path}.{k}" if path else k, depth + 1)
        elif isinstance(node, list):
            out.append("%s: array of %d" % (path or "$", len(node)))
            recs = [x for x in node if isinstance(x, dict)]
            if recs:
                out.append("%s[0] sample: %s" % (path or "$", _clip(json.dumps(recs[0], ensure_ascii=False), width * 2)))
                for key in list(recs[0].keys())[:20]:
                    vals = [json.dumps(r.get(key), sort_keys=True) for r in recs if key in r]
                    distinct = sorted(set(vals))
                    if len(distinct) <= 8:
                        dist = ", ".join("%s x%d" % (v, vals.count(v)) for v in distinct)
                        out.append("  .%s values: %s" % (key, _clip(dist, width)))
                    else:
                        out.append("  .%s: %d distinct values" % (key, len(distinct)))

    walk(data, "", 0)
    return "\n".join(out)


def gist(text: str, *, head: int, tail: int, signals: int, width: int = 240) -> str:
    """JSON: structure summary. Text: first lines, ranked error/warning shapes from the middle, common shapes, last lines."""
    stripped = text.strip()
    if stripped[:1] in "[{":
        try:
            return _json_gist(json.loads(stripped), width)
        except ValueError:
            pass
    lines = text.splitlines()
    n = len(lines)
    if n <= head + tail + signals:
        return "\n".join(_clip(l, width) for l in lines)
    parts = ["--- first %d lines ---" % head]
    parts += [_clip(l, width) for l in lines[:head]]
    parts += _signal_section(lines, head, n - tail, signals, width)
    parts += _shape_section(lines, 6, width)
    parts.append("--- last %d lines (from L%d) ---" % (tail, n - tail + 1))
    parts += [_clip(l, width) for l in lines[n - tail :]]
    return "\n".join(parts)


def delta(prev: str, new: str, *, max_added: int = 40, max_removed: int = 15, width: int = 240) -> Optional[str]:
    """Compact change report between two runs of the same command, or None if they differ too much."""
    from collections import Counter

    a, b = prev.splitlines(), new.splitlines()
    ca, cb = Counter(a), Counter(b)
    rem_c, add_c = ca - cb, cb - ca
    n_rem, n_add = sum(rem_c.values()), sum(add_c.values())
    if n_add + n_rem > 0.6 * max(len(a), len(b), 1):
        return None
    added, seen = [], Counter()
    for i, l in enumerate(b):
        if seen[l] < add_c.get(l, 0):
            seen[l] += 1
            added.append("L%d + %s" % (i + 1, _clip(l, width)))
    removed, seen = [], Counter()
    for l in a:
        if seen[l] < rem_c.get(l, 0):
            seen[l] += 1
            removed.append("  - %s" % _clip(l, width))
    out = ["%d lines unchanged, %d lines gone, %d lines new." % (len(b) - n_add, n_rem, n_add)]
    if added:
        out.append("--- new lines%s ---" % ("" if len(added) <= max_added else " (first %d of %d)" % (max_added, len(added))))
        out += added[:max_added]
    if removed:
        out.append("--- lines gone%s ---" % ("" if len(removed) <= max_removed else " (first %d of %d)" % (max_removed, len(removed))))
        out += removed[:max_removed]
    out.append("--- last 5 lines ---")
    out += [_clip(l, width) for l in b[-5:]]
    return "\n".join(out)
