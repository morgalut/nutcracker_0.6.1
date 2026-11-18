#!/usr/bin/env python3
"""Bump a component's version everywhere it appears, and open a changelog section for it.

  python tools/bump_version.py plugin 0.7.1 "short title"
  python tools/bump_version.py engine 0.5.0 "short title"
  python tools/bump_version.py plugin patch|minor|major "short title"

plugin: both plugin.json files, marketplace.json, README headers, CHANGELOG (both copies), new deck folder.
engine: pyproject.toml, Cargo workspace crates stay independent (internal), docs/presentations folder.
Then: fill in the CHANGELOG section, run ./build.sh, commit, tag (see VERSIONING.md).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "nutcracker-claude-code"
ENGINE = ROOT / "nutcracker-engine-src"
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def current(component: str) -> str:
    if component == "plugin":
        return json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["version"]
    return re.search(r'^version\s*=\s*"([^"]+)"', (ENGINE / "pyproject.toml").read_text(), re.M).group(1)


def next_version(cur: str, how: str) -> str:
    if SEMVER.match(how):
        return how
    major, minor, patch = map(int, SEMVER.match(cur).groups())
    return {"major": f"{major + 1}.0.0", "minor": f"{major}.{minor + 1}.0", "patch": f"{major}.{minor}.{patch + 1}"}[how]


def sub(path: Path, pattern: str, repl: str, count: int = 0) -> None:
    text = path.read_text()
    new, n = re.subn(pattern, repl, text, count=count, flags=re.M)
    if n == 0:
        raise SystemExit(f"no version found in {path.relative_to(ROOT)} (pattern {pattern!r})")
    path.write_text(new)


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("plugin", "engine"):
        print(__doc__)
        return 2
    component, how = argv[0], argv[1]
    title = argv[2] if len(argv) > 2 else "TODO title"
    cur = current(component)
    new = next_version(cur, how)
    if tuple(map(int, new.split("."))) <= tuple(map(int, cur.split("."))):
        raise SystemExit(f"{component} {new} is not newer than {cur}")

    if component == "plugin":
        for p in (PLUGIN / ".claude-plugin/plugin.json", PLUGIN / "extras/variant_with_agent/.claude-plugin/plugin.json"):
            sub(p, r'"version": "[^"]+"', f'"version": "{new}"', 1)
        m = ROOT / ".claude-plugin/marketplace.json"
        data = json.loads(m.read_text())
        next(p for p in data["plugins"] if p["name"] == "nutcracker")["version"] = new
        m.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        for d in (PLUGIN, PLUGIN / "extras/variant_with_agent"):
            sub(d / "README.md", r"— v\d+\.\d+\.\d+", f"— v{new}", 1)
            sub(d / "README.md", r"manifest \(v\d+\.\d+\.\d+\)", f"manifest (v{new})", 1)
            cl = d / "CHANGELOG.md"
            cl.write_text(cl.read_text().replace("# Changelog\n\n", f"# Changelog\n\n## {new} — {title}\n* TODO ({date.today()})\n\n", 1))
        tag = f"plugin-v{new}"
    else:
        sub(ENGINE / "pyproject.toml", r'^version\s*=\s*"[^"]+"', f'version = "{new}"', 1)
        tag = f"engine-v{new}"

    deck = ROOT / "docs" / "presentations" / tag
    deck.mkdir(parents=True, exist_ok=True)
    print(f"{component} {cur} -> {new}\n"
          f"next: fill in the CHANGELOG section; deck folder {deck.relative_to(ROOT)}/ (copy docs/presentations/TEMPLATE.md);\n"
          f"      ./build.sh; git commit; after merge to main: git tag {tag} && git push origin {tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
