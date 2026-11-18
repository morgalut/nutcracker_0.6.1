#!/usr/bin/env python3
"""Generate docs/report/CODE_INDEX.md: every tracked file, and in every source file every function, class,
method, Rust struct/enum/trait/fn, with its line number and the first line of its own docstring or doc comment.

    python tools/project_index.py           # write
    python tools/project_index.py --check   # exit 1 when the file is out of date (used by CI and build.sh)

Nothing is typed by hand here, so the index cannot silently miss a part of the project: a new function appears
on the next run, and CI fails until the index is regenerated. The "why" lives in docs/report/PROJECT_REPORT.md.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "report" / "CODE_INDEX.md"
SKIP_DIRS = ("nutcracker-claude-code/ab_results/",)  # raw run data: summarised per run, not per file
RS_ITEM = re.compile(r"^\s*(pub(\([^)]*\))?\s+)?(async\s+)?(fn|struct|enum|trait|type|const|static|mod|impl)\b\s*(<[^>]*>\s*)?([A-Za-z_][A-Za-z0-9_]*)?(.*)")


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    self_path = OUT.relative_to(ROOT).as_posix()  # the index never lists itself (its own size would never settle)
    return sorted(p for p in out.splitlines() if p and not p.startswith(SKIP_DIRS) and p != self_path)


def first_line(doc: str | None) -> str:
    if not doc:
        return ""
    line = doc.strip().splitlines()[0].strip()
    return line.replace("|", "\\|")


def py_items(path: Path) -> tuple[str, list[tuple[int, str, str]]]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return "", []
    items: list[tuple[int, str, str]] = []

    def walk(node, prefix: str) -> None:
        for n in getattr(node, "body", []):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                items.append((n.lineno, f"{prefix}{n.name}()", first_line(ast.get_docstring(n))))
            elif isinstance(n, ast.ClassDef):
                items.append((n.lineno, f"class {prefix}{n.name}", first_line(ast.get_docstring(n))))
                walk(n, f"{prefix}{n.name}.")

    walk(tree, "")
    return first_line(ast.get_docstring(tree)), items


def rs_items(path: Path) -> tuple[str, list[tuple[int, str, str]]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    module_doc = " ".join(l.strip()[3:].strip() for l in lines[:12] if l.strip().startswith("//!"))[:200]
    items, doc, depth = [], [], 0
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if s.startswith("///"):
            doc.append(s[3:].strip())
            continue
        m = RS_ITEM.match(raw)
        if m and depth <= 1 and m.group(4):
            kind, name, rest = m.group(4), m.group(6) or "", m.group(7) or ""
            if kind == "impl":
                label = "impl " + (name + rest).split("{")[0].strip()
            else:
                label = f"{kind} {name}"
            items.append((i, label.strip(), " ".join(doc).replace("|", "\\|")[:160]))
        if not s.startswith(("#[", "//")):
            doc = []
        depth += raw.count("{") - raw.count("}")
    return module_doc.replace("|", "\\|"), items


def other_summary(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return f"binary, {path.stat().st_size:,} bytes"
    for l in text.splitlines():
        s = l.strip()
        if s.startswith("#") and path.suffix in (".md",):
            return s.lstrip("# ").replace("|", "\\|")[:120]
        if s.startswith("name:") and path.suffix in (".yml", ".yaml"):
            return s[5:].strip()
        if s.startswith("# ") and path.suffix in (".sh", ".toml", ".yml", ".txt"):
            return s[2:].replace("|", "\\|")[:120]
    return f"{len(text.splitlines())} lines"


def render() -> str:
    files = tracked()
    by_dir: dict[str, list[str]] = defaultdict(list)
    for f in files:
        by_dir[str(Path(f).parent)].append(f)
    n_items = 0
    body: list[str] = []
    for d in sorted(by_dir):
        body += ["", f"### `{d}/`" if d != "." else "### repository root", ""]
        for f in by_dir[d]:
            p = ROOT / f
            n = sum(1 for _ in p.open("rb")) if p.suffix not in (".whl", ".pdf", ".zip") else 0
            if p.suffix == ".py":
                summary, items = py_items(p)
            elif p.suffix == ".rs":
                summary, items = rs_items(p)
            else:
                summary, items = other_summary(p), []
            body.append(f"- **`{Path(f).name}`** ({n} lines){' — ' + summary if summary else ''}")
            for line, label, doc in items:
                body.append(f"  - L{line} `{label}`{' — ' + doc if doc else ''}")
            n_items += len(items)
    head = [
        "# Code index (generated)",
        "",
        "Generated by `python tools/project_index.py` from the tracked files. **Do not edit by hand**; CI fails when",
        "it is out of date. It lists every file and, in every Python and Rust file, every function, class, method,",
        "struct, enum, trait and impl with its line number and the first line of its own docstring or doc comment.",
        "What each part is *for* and *why* it exists: [`PROJECT_REPORT.md`](PROJECT_REPORT.md).",
        "",
        f"{len(files)} files, {n_items} code items. Raw A/B run data (`nutcracker-claude-code/ab_results/`) is summarised",
        "per run in `docs/evidence/EVIDENCE.md` instead of per file.",
    ]
    return "\n".join(head + body) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("docs/report/CODE_INDEX.md is out of date: run python tools/project_index.py", file=sys.stderr)
            return 1
        print("code index up to date")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
