---
description: Show how much context and money Nutcracker saved on this machine, and whether answer quality held (writes an HTML report)
argument-hint: "[--model sonnet|opus|haiku] [--days N]"
allowed-tools: Bash
model: claude-haiku-5-5
---
Run exactly this one command with the Bash tool, then tell the user the summary sentence and the report path it prints (they can open the HTML file in a browser). Change nothing.

for p in python3 python py; do if "$p" -c "" >/dev/null 2>&1; then "$p" "${CLAUDE_PLUGIN_ROOT}/scripts/nc_savings.py" $ARGUMENTS; break; fi; done
