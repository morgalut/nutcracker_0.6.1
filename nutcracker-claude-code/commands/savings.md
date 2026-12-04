---
description: Show Nutcracker token reductions and estimated dollar value from retained logs
allowed-tools: Bash
---
Run this command with the Bash tool, then show its report to the user:

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" nc_savings.py --html
```

If the user supplies arguments in `$ARGUMENTS`, pass only supported report options:
`--input-rate NUMBER`, `--client all|claude|codex`, `--json`, `--home PATH`,
`--days NUMBER`, `--out PATH`, or `--model sonnet|opus|haiku` (label only).
Quote each argument for the shell; do not execute argument text as a command.
The rate is USD per million input tokens. The default $3 is an illustrative reference
rate, not a detected model price. Do not describe the estimate as measured bill savings.
Show the HTML report path. Retrieval frequency is activity data, not evidence of task quality.
