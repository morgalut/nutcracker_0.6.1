"""Compatibility imports for the Claude Code launcher.

The engine is loaded on first use, never at import, so the hook and the MCP server still start (and fail open)
when it is missing or too old.
"""
import functools
import sys
from pathlib import Path


@functools.lru_cache(maxsize=None)
def load():
    """(store module, capture function) of the engine's `outputs` package. Raises ImportError if unavailable."""
    try:
        from nutcracker_ai.outputs import store
        from nutcracker_ai.outputs.processing import capture
    except ImportError:
        # A source checkout can use an older installed native wheel during development.
        sources = (parent / "nutcracker-engine-src" / "python" / "nutcracker_ai"
                   for parent in Path(__file__).resolve().parents)
        source = next((path for path in sources if (path / "outputs").is_dir()), None)
        if source is None:
            raise
        sys.path.insert(0, str(source))
        from outputs import store
        from outputs.processing import capture
    return store, capture


<<<<<<< HEAD
def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    store, capture = load()
    return capture if name == "capture" else getattr(store, name)
=======
def home() -> Path:
    base = Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker")) / "claude-code"
    base.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(base, 0o700)
    return base


def safe_session_id(session_id: str) -> str:
    sid = re.sub(r"[^0-9A-Za-z_-]", "", session_id or "")
    if len(sid) < 4:
        raise ValueError("missing or invalid session_id")
    return sid


def session_path(session_id: str) -> Path:
    return home() / f"{safe_session_id(session_id)}.json"


def short_id(session_id: str) -> str:
    return safe_session_id(session_id)[:8]


def make_ref(session_id: str, entry_id: int) -> str:
    return f"nc:{short_id(session_id)}:{entry_id}"


def session_files(prefix: str = ""):
    """Session files only (<id>.json), never sidecars such as <id>.cmds.json or <id>.stats.jsonl."""
    return [p for p in home().glob(f"{prefix}*.json") if "." not in p.stem]


def parse_ref(ref: str) -> tuple[Path, int]:
    m = REF_RE.match((ref or "").strip())
    if not m:
        raise ValueError('expected a ref like "nc:3f9a2c1b:42"')
    prefix, entry_id = m.group(1), int(m.group(2))
    matches = sorted(session_files(prefix))
    if len(matches) != 1:
        raise LookupError(f"no unique stored session for {prefix!r}")
    return matches[0], entry_id


def latest_session() -> Optional[Path]:
    files = sorted(session_files(), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """Exclusive lock for read-modify-write (parallel tool calls run parallel hooks).

    POSIX: fcntl.flock. Windows has no fcntl: msvcrt.locking on the first byte of the lock file (it retries for
    about 10 s, then raises; we keep waiting, like flock does).
    """
    lock = path.with_suffix(".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def new_engine():
    from nutcracker_ai import NutCracker

    # tokenizer=None: fast 4-chars-per-token estimate; we only store and search, we never build views here.
    return NutCracker(tokenizer=None)


def load_engine(path: Path):
    from nutcracker_ai import NutCracker

    if path.exists():
        return NutCracker.load(str(path), tokenizer=None)
    return new_engine()


ENTRY_MAX_BYTES = 1_000_000  # the engine refuses entries over 1 MiB; larger output is stored as several parts


def split_parts(text: str, limit: int = ENTRY_MAX_BYTES) -> list[str]:
    """Split text at line boundaries into parts of at most `limit` UTF-8 bytes; "".join(parts) == text."""
    if len(text.encode("utf-8")) <= limit:
        return [text]
    parts, cur, cur_bytes = [], [], 0
    for line in text.splitlines(keepends=True):
        pieces = [line]
        if len(line.encode("utf-8")) > limit:  # one huge line: cut by characters (<= 4 bytes each)
            step = limit // 4
            pieces = [line[i:i + step] for i in range(0, len(line), step)]
        for piece in pieces:
            n = len(piece.encode("utf-8"))
            if cur and cur_bytes + n > limit:
                parts.append("".join(cur))
                cur, cur_bytes = [], 0
            cur.append(piece)
            cur_bytes += n
    if cur:
        parts.append("".join(cur))
    return parts


def _parts_path(path: Path) -> Path:
    return path.with_suffix(".parts.json")


def _load_parts(path: Path) -> dict:
    try:
        return json.loads(_parts_path(path).read_text())
    except Exception:
        return {}


def store_output(ctx, path: Path, call_id: str, tool: str, args: str, text: str) -> int:
    """Add one tool output (any size) to ctx and return the entry id its ref uses. Caller holds the lock and saves.

    Output over the engine's per-entry limit is stored as continuation entries; <session>.parts.json records them.
    """
    from nutcracker_ai import DuplicateToolCallIdError

    def add(cid: str, chunk: str) -> int:
        try:
            ctx.tool_call(cid, tool, args)
        except DuplicateToolCallIdError:  # replayed/resumed id: keep both, never fail the store
            cid = f"{cid}#{len(ctx)}"
            ctx.tool_call(cid, tool, args)
        return ctx.tool_result(cid, tool, chunk)

    chunks = split_parts(text)
    ids = [add(call_id if k == 0 else f"{call_id}#p{k}", c) for k, c in enumerate(chunks)]
    if len(ids) > 1:
        parts = _load_parts(path)
        parts[str(ids[0])] = ids
        tmp = _parts_path(path).with_suffix(".tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(parts, f)
        os.replace(tmp, _parts_path(path))
    return ids[0]


def owner_id(path: Path, entry_id: int) -> int:
    """The id a ref should use: the first part of a split output, or the entry itself.

    Search can hit a continuation part (`call#p2`); its ref must still restore the whole output.
    """
    for first, ids in _load_parts(path).items():
        if entry_id in ids:
            return int(first)
    return entry_id


def restore_output(ctx, path: Path, entry_id: int) -> str:
    """Full text of a stored output, joining its parts if it was split."""
    entry_id = owner_id(path, entry_id)
    ids = _load_parts(path).get(str(entry_id)) or [entry_id]
    return "".join(ctx.restore(int(i)) for i in ids)


def prune(max_age_days: int) -> int:
    """Delete stored sessions older than max_age_days. Returns how many were removed."""
    if max_age_days <= 0:
        return 0
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    for p in session_files():
        with contextlib.suppress(OSError):
            if p.stat().st_mtime < cutoff:
                p.unlink()
                p.with_suffix(".lock").unlink(missing_ok=True)
                p.with_suffix(".stats.jsonl").unlink(missing_ok=True)
                p.with_suffix(".mcp.jsonl").unlink(missing_ok=True)
                p.with_suffix(".cmds.json").unlink(missing_ok=True)
                p.with_suffix(".parts.json").unlink(missing_ok=True)
                removed += 1
    return removed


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
>>>>>>> release/plugin-v0.7.0
