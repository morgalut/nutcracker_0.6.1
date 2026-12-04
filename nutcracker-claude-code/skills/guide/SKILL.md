---
name: guide
description: What the Nutcracker plugin is, how much it saves, and how to use, set up, configure or troubleshoot it. Use when the user asks about Nutcracker, "/nutcracker:..." commands, "[nutcracker]" gists or nc:... refs, why tool output looks shortened, how to install or update the plugin, how much money or context it saved, or why it is not saving context.
---
# Nutcracker plugin

Nutcracker keeps large tool output out of Claude's context. A hook stores the full output of Bash, Grep, Glob,
WebFetch, WebSearch and MCP tools on the local disk and shows Claude a short **gist** instead: a header that starts
with `[nutcracker]`, the first lines, the error lines and the last lines, plus a ref such as `nc:3f9a2c1b:42`.
Read, Edit and Write output is never shortened, and outputs under ~4,000 tokens (`NUTCRACKER_MIN_TOKENS`) pass through unchanged.
When the same command runs again, Claude sees only what changed since the previous run.

The full text stays in `NUTCRACKER_HOME` (default `~/.nutcracker`) until stored-output cleanup (7 days by default).
The persistent `savings.jsonl` ledger retains only sizes, timestamps, refs, and tool/session metadata.

## Getting the full output back

The gist is not the whole output. When a line that matters is not shown, call one of the plugin's MCP tools with the ref:

- `grep_context(ref, pattern)`: regex search in one stored output, with line numbers and context.
- `restore_context(ref, start_line, end_line)`: exact lines; prefer a range over restoring everything.
- `search_context(query)`: find stored output from earlier in the session.

Re-running a cheap command piped through `grep`/`tail` also works.

## Commands

| Command | What it does |
|---|---|
| `/nutcracker:setup` | One-time: installs the engine (`nutcracker-ai`) into `~/.nutcracker/venv`. Restart Claude Code afterwards. |
| `/nutcracker:doctor` | Changes nothing; reports plugin version, which Python the hooks use, and whether the engine imports. |
| `/nutcracker:savings [--input-rate NUMBER] [--days N]` | Recorded output reductions and an estimated USD input-token value; writes `~/.nutcracker/savings-report.html`. Retrieval activity is shown separately. |
| `/nutcracker:quick <request>` | Runs a routine request (fix a failing test, find an error in logs) on Haiku, which is cheaper. |

## Install and update

```
/plugin marketplace add morgalut/nutcracker_0.6.1
/plugin install nutcracker@nutcracker
/nutcracker:setup
```

Update with `claude plugin marketplace update nutcracker`, then `claude plugin update nutcracker@nutcracker`,
run setup and restart the client. For the one-command installer, rerun that installer instead; it uses the
`nutcracker-download` marketplace. Needs Python 3.10+. The plugin is copied into Claude
Code's plugin cache, so it does not need a checkout of this repository on the machine.

## Troubleshooting

Start with `/nutcracker:doctor`; its last line says OK or names the problem.

- **"engine ... is not installed"** at session start, or doctor says PROBLEM: run `/nutcracker:setup`, then restart
  Claude Code (or `/mcp` to reconnect). Without the engine the plugin does nothing; tool output is left as it was.
- **Setup fails on macOS, Windows or Linux ARM**: setup tries bundled binary packages, PyPI, then the matching
  GitHub plugin release. Public releases need to finish building before installation. Release archives contain
  packages for Windows x64, macOS Intel/Apple Silicon, and glibc Linux x64/ARM64. Check network access or use
  a native wheel from CI. A source checkout may contain only a Linux wheel; rebuilding from source needs Rust.
- **Hooks use the wrong Python**: set `NUTCRACKER_PYTHON` to an interpreter that has the engine.
- **The `nutcracker` MCP tools are missing**: run `/mcp` and check the `nutcracker` server. It starts as
  `${NUTCRACKER_PYTHON:-python3}`. On Windows, `/nutcracker:setup` sets `NUTCRACKER_PYTHON` for you: restart Claude Code
  from a new terminal afterwards.
- **Windows**: install Git for Windows (Claude Code's Bash tool and this plugin's hooks run in Git Bash).

## Reading savings reports

The default $3 per million tokens is an illustrative reference rate, not a detected model price. Use the user's
applicable `--input-rate` to value reductions. Dollar figures estimate one input pass and are not measured bill
savings or a guaranteed lower bound: caching, client truncation, repeated turns, output costs, and task behavior
can change the actual bill. Subscriptions do not receive cash refunds. A net reference estimate subtracts retrieval
output and may be negative. How often output is reopened does not establish task quality.

The size-only ledger survives full-output cleanup. Older history is limited to retained legacy logs; `--days N`
uses file modification times for old records without timestamps. `--model` is accepted only as a label.

## Settings (environment variables)

| Variable | Effect |
|---|---|
| `NUTCRACKER_DISABLE=1` | Turn the plugin off without uninstalling. |
| `NUTCRACKER_WRAP_BASH=0` | Do not wrap Bash commands (only shorten after the fact). |
| `NUTCRACKER_MIN_TOKENS` | Size in tokens above which output is shortened (default 4000). |
| `NUTCRACKER_RETENTION_DAYS` | Days stored output is kept (default 7). |
| `NUTCRACKER_HOME` | Where the venv and stored output live (default `~/.nutcracker`). |
| `NUTCRACKER_PYTHON` | Interpreter for the hooks and MCP server. |
