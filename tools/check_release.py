#!/usr/bin/env python3
"""Consistency checks for this repo (CI and build.sh). Standard library only.

  python tools/check_release.py               versions agree, manifests parse, extras scripts match
  python tools/check_release.py --tag TAG     also: TAG matches (plugin-vX.Y.Z -> plugin.json, engine-vX.Y.Z -> pyproject)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "nutcracker-claude-code"
ENGINE = ROOT / "nutcracker-engine-src"


def main(argv):
    errors = []
    plugin_v = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["version"]
    extras_v = json.loads((PLUGIN / "extras/variant_with_agent/.claude-plugin/plugin.json").read_text())["version"]
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
    entry = next((p for p in market["plugins"] if p["name"] == "nutcracker"), None)
    engine_v = re.search(r'^version\s*=\s*"([^"]+)"', (ENGINE / "pyproject.toml").read_text(), re.M).group(1)
    if entry is None:
        errors.append("marketplace.json has no 'nutcracker' plugin")
    elif entry.get("version") != plugin_v:
        errors.append(f"marketplace.json version {entry.get('version')} != plugin.json {plugin_v}")
    if extras_v != plugin_v:
        errors.append(f"extras variant version {extras_v} != plugin.json {plugin_v}")
    if not (PLUGIN / "CHANGELOG.md").read_text().count(f"## {plugin_v}"):
        errors.append(f"CHANGELOG.md has no '## {plugin_v}' section")
    for f in ("nc_hook.py", "nc_store.py", "nc_mcp.py", "nc_ledger.py", "nc_savings.py", "setup.py", "run.sh"):
        if (PLUGIN / "scripts" / f).read_bytes() != (PLUGIN / "extras/variant_with_agent/scripts" / f).read_bytes():
            errors.append(f"extras/variant_with_agent/scripts/{f} differs from scripts/{f}")
    for p in [PLUGIN / "hooks/hooks.json", PLUGIN / ".mcp.json"]:
        json.loads(p.read_text())
    if "--tag" in argv:
        tag = argv[argv.index("--tag") + 1]
        m = re.fullmatch(r"(plugin|engine)-v(.+)", tag)
        if not m:
            errors.append(f"tag {tag!r} must look like plugin-v1.2.3 or engine-v1.2.3")
        elif m.group(2) != {"plugin": plugin_v, "engine": engine_v}[m.group(1)]:
            errors.append(f"tag {tag} does not match the {m.group(1)} version "
                          f"({plugin_v if m.group(1) == 'plugin' else engine_v})")
        elif m.group(1) == "plugin":
            cl = (PLUGIN / "CHANGELOG.md").read_text()
            section = cl.split(f"## {plugin_v}", 1)[1].split("\n## ", 1)[0]
            if "TODO" in section:
                errors.append(f"CHANGELOG section {plugin_v} still contains TODO")
    for e in errors:
        print("ERROR:", e)
    print(f"plugin {plugin_v} · engine {engine_v} · " + ("OK" if not errors else f"{len(errors)} problem(s)"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
