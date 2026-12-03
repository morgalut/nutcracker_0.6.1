---
description: One-time setup — install the Nutcracker engine so large outputs get summarized
allowed-tools: Bash
model: claude-haiku-5-5
---
Run exactly this one command with the Bash tool (timeout 600000), then tell the user its last line. Do nothing else.

for p in python3 python py; do if "$p" -c "" >/dev/null 2>&1; then "$p" "${CLAUDE_PLUGIN_ROOT}/scripts/setup.py"; break; fi; done
