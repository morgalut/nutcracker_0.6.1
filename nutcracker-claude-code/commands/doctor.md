---
description: Check that Nutcracker works on this machine (plugin version, Python used by the hooks, engine installed)
allowed-tools: Bash
model: claude-haiku-5-5
---
Run exactly this one command with the Bash tool, then show the user its output and, if the last line says PROBLEM, the fix it names. Change nothing.

python3 "${CLAUDE_PLUGIN_ROOT}/scripts/setup.py" --check || python "${CLAUDE_PLUGIN_ROOT}/scripts/setup.py" --check
