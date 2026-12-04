---
name: nutcracker
description: Reduce verbose build, test, lint, and log output with Nutcracker, retrieve saved output, and report estimated token and dollar savings.
---

For commands expected to produce large logs, invoke the installed wrapper through
the normal shell tool:

```text
@@PYTHON@@ -X utf8 @@WRAPPER@@ --home @@HOME@@ -- COMMAND ARG ...
```

The installer replaces the path tokens above with quoted absolute paths. Pass an
explicit argument list; for shell syntax, use the platform's shell as the command
(for example `bash -lc 'npm test'` or `powershell -NoProfile -Command 'npm test'`).
Keep the same working directory, sandbox, permissions, and approvals the original
command requires. If approval is required, show the underlying command and its
purpose; the wrapper does not authorize its execution.

Small outputs pass through. Large outputs become a gist with an `nc:` reference;
use Nutcracker's MCP `grep_context` or `restore_context` to inspect omitted details.
Pass a reference to `search_context` to select the workspace's stored outputs.
Exit codes are preserved. File reads and edits should use the usual file tools.

This integration applies to commands run through the wrapper. Other Codex tool
outputs are not intercepted. If the wrapper or MCP server is unavailable, report
that and use the original command with the same permissions.

When asked how much Nutcracker has saved, run this read-only report through the
normal shell tool:

```text
@@PYTHON@@ -X utf8 @@REPORT@@ --home @@HOME@@
```

Use `--input-rate NUMBER` for the user's USD price per million input tokens and
`--client codex` to restrict the report to Codex. The default $3 is an illustrative
reference rate, not a detected model price. Show the report's qualifications: its
dollar value is an estimate for one input pass, not measured bill savings. New
size-only ledger history survives stored-output cleanup; older usage is limited
to retained legacy logs. `--days N` filters the report; `--html` or `--out PATH`
writes a browser report when requested. Retrieval activity is not a measure of
task quality. If no reductions exist, report that plainly.
