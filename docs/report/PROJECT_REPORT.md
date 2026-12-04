# Nutcracker — complete project report

*State of branch `release/plugin-v0.7.0`, 2026-11-18. Plugin 0.7.1, engine 0.4.0.*

This report explains every part of the project: what it is, what it does, and **why it exists**. It has three
layers, because one document cannot usefully annotate all ~31,000 lines by hand and still stay correct:

| Layer | Where | Covers |
|---|---|---|
| 1. Architecture and reasons | this file, §1–§3 | what the product is, how the parts talk, the decisions behind them |
| 2. Line-by-line | this file, §4 | the plugin core that runs inside every Claude Code session (~1,100 lines), every line or block |
| 3. Every file and every code item | [`CODE_INDEX.md`](CODE_INDEX.md) (generated) | every tracked file; every function, class, method, struct, enum, trait and impl (totals in its header) with line number and its own doc line |

Layer 3 is generated from the source by `tools/project_index.py`, and CI fails when it is stale, so it cannot quietly
miss a part. §5–§9 explain each remaining component (engine, harness, tooling, docs) at the level of its files and
functions; open `CODE_INDEX.md` next to them to see every item inside a file. §10 lists problems found while writing
this report.

---

## Contents

1. [What the project is, in one page](#1-what-the-project-is-in-one-page)
2. [Complete structure](#2-complete-structure)
3. [How the parts work together at runtime](#3-how-the-parts-work-together-at-runtime)
4. [The plugin, line by line](#4-the-plugin-line-by-line)
5. [The engine (`nutcracker-engine-src/`)](#5-the-engine-nutcracker-engine-src)
6. [The measurement harness (`nutcracker-claude-code/ab/`)](#6-the-measurement-harness-nutcracker-claude-codeab)
7. [Tests](#7-tests)
8. [Repository tooling, build and CI](#8-repository-tooling-build-and-ci)
9. [Documents and evidence](#9-documents-and-evidence)
10. [Problems found while writing this report](#10-problems-found-while-writing-this-report)
11. [Configuration reference](#11-configuration-reference)
12. [Keeping this report true](#12-keeping-this-report-true)

---

## 1. What the project is, in one page

**Problem.** Claude Code re-sends the whole conversation on every API call. A command that prints a large log stays
in that conversation and is paid for again on every later turn; worse, Claude Code itself cuts output over ~30 KB
to a 2 KB preview, so the model often cannot see the part it needs and spends extra turns digging.

**Product.** Three parts:

1. **The plugin** (`nutcracker-claude-code/`) — installed into Claude Code. It intercepts large tool output, stores
   the full text, and gives the model a *gist* (head, rare error lines from the middle, common line shapes, tail)
   plus a reference `nc:<session>:<id>`. Claude can fetch any part back with MCP tools (`grep_context`,
   `restore_context`, `search_context`). It also ships `/nutcracker:quick` (run a routine request on Haiku) and
   `/nutcracker:setup` (install the engine).
2. **The engine** (`nutcracker-engine-src/`) — a Rust library with a Python API (`nutcracker_ai`). It stores
   content immutably, digest-verified, restorable, searchable. The plugin uses only its store/restore/search part;
   the engine can do much more (token-budgeted views for your own agent loop, quarantine, summaries).
3. **The evidence system** (`ab/`, `ab_results/`, `tools/`, `docs/`) — real Claude Code sessions with and without the
   plugin, same task and seed, success checked by script, rules written before the data. Every number in every
   document is generated from these raw results.

**What the evidence says** (details in `docs/evidence/EVIDENCE.md`): gists save −6.0% on Sonnet (pre-registered
PASS), nothing measurable on Haiku; routing routine work to Haiku is 8.9× cheaper; batching jobs saves ~48%. With
enough steps Claude is already correct, so the plugin does not make it *more* correct; under a tight turn limit
it leaned that way (5/24 → 11/24, p = 0.07, not significant).

---

## 2. Complete structure

Every directory, with what it holds and why it exists. Every individual file is listed in `CODE_INDEX.md`. Raw run data under `ab_results/` is described per run, not per file.

```
Nutcracker/
│
├── README.md                     Landing page: what it is, install in 3 commands, results, repo map
├── VERSIONING.md                 SemVer rules, tag names (plugin-vX.Y.Z / engine-vX.Y.Z), release steps
├── build.sh                      One command: Rust tests → wheel → Python tests → repo checks → plugin tests → zip
├── .gitignore                    Build caches, dist/, target/, ab_runs/, *.zip (zips ship via GitHub Releases)
├── .claude-plugin/
│   └── marketplace.json          Makes this repo a Claude Code marketplace: /plugin marketplace add <repo>
├── .github/workflows/
│   ├── ci.yml                    Every PR/push: repo checks, Rust (fmt, clippy, tests), Python 3.10/3.13/3.14, plugin on Linux+macOS
│   ├── plugin-release.yml        Tag plugin-vX.Y.Z → tests → zip → GitHub Release with the CHANGELOG section
│   └── engine-release.yml        Tag engine-vX.Y.Z → wheels for 5 platforms → release gate → PyPI (trusted publishing)
├── tools/                        Repository tooling (all standard-library Python except the PDF makers)
│   ├── check_release.py          Versions agree everywhere; extras copy identical; tag matches version
│   ├── bump_version.py           Bump a version in every place + CHANGELOG stub + presentation folder
│   ├── evidence.py               Regenerate docs/evidence/EVIDENCE.md from ab_results/ (--check for CI)
│   ├── make_proof_pdf.py         Evidence PDF (charts, tables, the release's case) from raw data
│   ├── cases.py                  Step-by-step case studies from session stream logs → Markdown + PDF
│   └── project_index.py          Regenerate docs/report/CODE_INDEX.md (--check for CI)
├── docs/
│   ├── report/                   THIS report + the generated code index
│   ├── evidence/EVIDENCE.md      Generated index of every run and lever
│   ├── feasibility/              Feasibility report: verdict, risks, recommendation
│   └── presentations/            README (rules), TEMPLATE, one folder per release tag (deck, PDFs, case studies)
│
├── nutcracker-claude-code/       ══ THE PLUGIN ══
│   ├── .claude-plugin/plugin.json   Plugin manifest (name, version)
│   ├── hooks/hooks.json          Which Claude Code events call nc_hook.py
│   ├── .mcp.json                 Starts the MCP server nc_mcp.py
│   ├── commands/                 Slash commands: quick.md (Haiku routing), setup.md (engine install)
│   ├── scripts/                  The runtime code (§4): run.sh, nc_hook.py, nc_store.py, nc_mcp.py, setup.py
│   ├── engine_patch/             Bundled Linux x86_64 engine wheel (until PyPI) + an experimental engine patch
│   ├── extras/                   Variant with the Haiku "investigator" subagent (measured worse; kept opt-in)
│   ├── tests/                    Plugin end-to-end tests + harness tests
│   ├── ab/                       A/B harness: runner, task suites, report, pre-registrations (§6)
│   ├── ab_results/               Raw data of every run: results.jsonl, report, meta, full session streams
│   ├── README.md, CHANGELOG.md   User docs and release history
│
└── nutcracker-engine-src/        ══ THE ENGINE ══
    ├── Cargo.toml, Cargo.lock, rust-toolchain.toml    Rust workspace, pinned dependencies and toolchain
    ├── pyproject.toml            Python package (maturin builds the Rust extension into an abi3 wheel)
    ├── crates/                   8 Rust crates (§5.2): domain → application → memory/audit/ledger/auth/assembly → manager → python
    ├── python/nutcracker_ai/     The Python package users import (§5.3)
    ├── python/tests/             157 Python tests (+ opt-in live provider tests)
    ├── evals/                    Benchmarks: adversarial safety, agent bench, NutBench, LongMemEval retrieval
    ├── examples/agent_loop.py    Runnable demo, no API key
    ├── schemas/, tests/fixtures/ JSON schemas and fixtures (digest canonicalisation, v0.3 session compatibility)
    ├── tools/release_gate.py     Refuses to publish when licence, evidence or artifacts are wrong
    └── docs/, DESIGN.md, README.md   Design (2,387 lines), contracts, research, current benchmark evidence
```

**Why two top-level products in one repository:** the plugin depends on an exact engine API and the evidence
compares plugin versions; one repository lets one CI run test them together and one commit pin both.

---

## 3. How the parts work together at runtime

### 3.1 Install

```
/plugin marketplace add morgalut/nutcracker_0.6.1     reads .claude-plugin/marketplace.json → source ./nutcracker-claude-code
/plugin install nutcracker@nutcracker                  Claude Code copies the plugin, registers hooks + MCP server
/nutcracker:setup                                      runs scripts/setup.py on Haiku → ~/.nutcracker/venv with nutcracker_ai
```

### 3.2 One Bash command with large output

```
Claude decides: Bash("python tools/fetch_logs.py")
   │
   ▼ PreToolUse hook  (hooks.json → sh run.sh nc_hook.py → pre_tool_use)
   rewrites the command:   { <original command> } > ~/.nutcracker/claude-code/.out-<sid>-<call>  2>&1
                           then:  python nc_hook.py --emit <file> <sid> <call>
   │
   ▼ Bash runs the rewritten command in Claude Code's shell (cd/export still persist)
   │
   ▼ emit():  read the file → shrink()
        small (< ~16 KB)      → print the original text unchanged
        large                 → store full text in the engine session file
                                → print "[nutcracker] … GIST … stored as nc:3f9a2c1b:2" + gist
        same command again    → print a change report (delta) against the previous run
   │
   ▼ Claude sees the gist (a few KB) instead of 2 KB preview or 400 KB of log
   │
   ▼ if it needs more: MCP tool grep_context(ref, pattern) / restore_context(ref, lines)
        nc_mcp.py → parse ref → open that session file → restore text (joining parts) → return lines
```

### 3.3 Why a *Pre*ToolUse wrapper and not just PostToolUse

Version 0.3 found that for large Bash output Claude Code persists the output to a file and shows a 2 KB preview
*before* PostToolUse replacement can take effect, so a PostToolUse gist never reached the model. Wrapping the
command makes the gist the command's own output. PostToolUse still handles other tools (Grep, Glob, WebFetch,
WebSearch, MCP tools).

### 3.4 Files written at runtime (`${NUTCRACKER_HOME:-~/.nutcracker}/claude-code/`, mode 0700)

| File | Written by | Purpose |
|---|---|---|
| `<session>.json` | engine `save` (atomic) | every stored output of one Claude Code session |
| `<session>.lock` | `nc_store.locked` | exclusive lock: parallel tool calls run parallel hooks |
| `<session>.cmds.json` | `shrink` | command → last entry id, for change reports on reruns |
| `<session>.parts.json` | `store_output` | first entry id → all part ids, for outputs over 1 MiB |
| `<session>.stats.jsonl` | `log_stats` | sizes of each shrink (no content), read by the A/B harness |
| `<session>.mcp.jsonl` | `nc_mcp.log_call` | sizes of each MCP call (no content), read by the harness |
| `.out-<sid>-<call>` (+ `.cmd`) | the wrapper | temporary capture of one command; deleted right after |

All files are created 0600. Sessions older than `NUTCRACKER_RETENTION_DAYS` (default 7) are pruned at session start.

---

## 4. The plugin, line by line

### 4.1 `.claude-plugin/plugin.json`

| Field | Why |
|---|---|
| `"name": "nutcracker"` | Namespace for commands (`/nutcracker:quick`) and MCP tools (`mcp__plugin_nutcracker_nutcracker__*`) |
| `"version": "0.7.0"` | Must match the marketplace entry and CHANGELOG; `tools/check_release.py` enforces it |
| `"description"`, `"author"`, `"license": "MIT"` | Shown in `/plugin`; MIT matches the engine licence |

### 4.2 `hooks/hooks.json`

| Entry | Matcher | Why |
|---|---|---|
| `PostToolUse` | `Bash\|Grep\|Glob\|WebFetch\|WebSearch\|mcp__.*` | Tools whose output can be large. `Read`/`Edit` are excluded here *and* in code: Claude edits against exact file text |
| `SessionStart` | (all) | Prune old sessions; tell the user when the engine is missing |
| `PreToolUse` | `Bash` | The wrapper (§3.3) |
| `"command": "sh \"${CLAUDE_PLUGIN_ROOT}/scripts/run.sh\" nc_hook.py"` | — | Always go through `run.sh` so the hook runs with the Python that has the engine. `sh` explicitly, so the executable bit does not matter after unzip |
| `"timeout": 30` | — | A hook must never hang Claude Code; 30 s covers storing a multi-MB output |

### 4.3 `.mcp.json`

`"command": "sh", "args": ["${CLAUDE_PLUGIN_ROOT}/scripts/run.sh", "nc_mcp.py"]` — starts the MCP server over
stdio with the same Python resolution as the hooks. The server name `nutcracker` becomes the middle part of the tool
names.

### 4.4 `scripts/run.sh` (20 lines)

| Line | Code | What and why |
|---|---|---|
| 1 | `#!/bin/sh` | POSIX sh, not bash: works on minimal systems and macOS |
| 2–6 | comments | The lookup order and usage |
| 7 | `here=$(dirname "$0")` | Directory of this script, so the plugin works wherever Claude Code installed it |
| 8 | `script="$here/$1"` | First argument is the script name (`nc_hook.py` / `nc_mcp.py`) |
| 9 | `shift` | Remaining arguments pass through (e.g. `--emit …`) |
| 10 | `venv="${NUTCRACKER_HOME:-$HOME/.nutcracker}/venv"` | The venv `setup.py` creates |
| 11–12 | `if [ -n "$NUTCRACKER_PYTHON" ]` | 1st choice: an explicit Python (the A/B harness and developers use this) |
| 13–14 | `elif [ -x "$venv/bin/python" ]` | 2nd: the setup venv on Linux/macOS |
| 15–16 | `elif [ -x "$venv/Scripts/python.exe" ]` | Same venv layout on Windows |
| 17–18 | `py=$(command -v python3 \|\| command -v python)` | Last resort: system Python (engine may be missing → hooks detect that and do nothing) |
| 20 | `exec "$py" "$script" "$@"` | `exec` replaces the shell, so stdin (the hook payload) and the exit code pass straight through |

### 4.5 `scripts/setup.py` (47 lines) — one-time engine install

| Lines | What and why |
|---|---|
| 1–6 | Docstring. Standard library only, because it runs *before* anything is installed |
| 9–13 | Imports: `venv` creates the environment, `subprocess` runs pip |
| 15 | `PLUGIN_ROOT` — two levels up from `scripts/`, to find `engine_patch/` |
| 19–21 | Refuse Python < 3.10: the engine wheel is `cp310-abi3` |
| 22–24 | Venv path; `Scripts/python.exe` on Windows (`os.name == "nt"`) |
| 25–27 | Create the venv only if missing (re-running setup is an upgrade, not a reinstall) |
| 28–29 | `pip install --upgrade --prefer-binary --find-links engine_patch nutcracker-ai`: PyPI when available, else the bundled wheel; `--prefer-binary` avoids a surprise Rust compile |
| 31–35 | On pip failure print one line starting `Nutcracker setup FAILED` (the slash command reports the last line to the user) and how to build from source |
| 36–40 | Verify the engine really imports in the venv, not just that pip said OK |
| 41–43 | `Nutcracker setup OK …` and the one action left: restart or `/mcp` so the MCP server reconnects with the engine |

### 4.6 `commands/setup.md` and `commands/quick.md`

* **setup.md** — frontmatter `allowed-tools: Bash` (the only tool needed), `model: claude-haiku-5-5` (a one-command
  job; measured ~$0.003). Body: run exactly `python3 setup.py || python setup.py` with a 10-minute timeout, report
  the last line, do nothing else — so a model cannot "help" by improvising an install.
* **quick.md** — `model: claude-haiku-5-5` routes the request to Haiku; `$ARGUMENTS` is the user's request; the
  closing line asks for batched commands, piping big output and a one-line answer. **Why:** the measured 8.9×
  saving (27/27 vs 27/27 tasks) comes from routing, the largest lever found.

### 4.7 `scripts/nc_store.py` (337 lines) — storage, refs, gist and delta

Shared by the hook (writer) and the MCP server (reader). The two processes share no memory; the **ref names the
file**, so nothing else is needed to find stored output.

| Lines | Code | What and why |
|---|---|---|
| 1–8 | module docstring | One engine session file per Claude Code session; ref format `nc:<8 chars>:<entry id>` |
| 19 | `REF_RE` | Strict ref syntax: 4–64 safe characters and a number. Anything else is rejected before touching the disk |
| 22–26 | `env_int` | Read an integer setting; a bad value falls back to the default instead of crashing a hook |
| 29–34 | `home()` | `$NUTCRACKER_HOME/claude-code`, created on demand, chmod 0700 (stored output may contain secrets) |
| 37–41 | `safe_session_id` | Strip everything but `[0-9A-Za-z_-]` → no path traversal through a session id; too short = error |
| 44–45 | `session_path` | `<home>/<sid>.json` |
| 48–53 | `short_id`, `make_ref` | The ref uses the first 8 characters: short for the model, unique in practice |
| 56–58 | `session_files` | Only `<id>.json`, never sidecars like `<id>.cmds.json` (`"." not in stem`) |
| 61–69 | `parse_ref` | Ref → (file, entry id); exactly one file must match the prefix, otherwise refuse (never guess) |
| 72–74 | `latest_session` | Newest session, used when `search_context` gets no ref |
| 77–112 | `locked` | Exclusive lock on `<session>.lock`: `fcntl.flock` on Linux/macOS, `msvcrt.locking` on Windows (retried until free, like flock). Claude Code runs parallel tool calls with parallel hooks, and two writers would lose entries (`test_parallel_hooks_do_not_lose_entries`, `test_lock_is_exclusive_and_released`) |
| 92–96 | `new_engine` | `NutCracker(tokenizer=None)`: the 4-chars-per-token estimate is enough because the plugin never builds views |
| 99–104 | `load_engine` | Load the session file if it exists, else a new engine |
| 107 | `ENTRY_MAX_BYTES = 1_000_000` | The engine refuses entries over 1 MiB. Before 0.6.2 such outputs silently passed through un-summarized |
| 110–129 | `split_parts` | Split at line boundaries into ≤ 1 MB parts; a single line longer than that is cut by characters (`limit // 4`, since a character is ≤ 4 UTF-8 bytes). Invariant: `"".join(parts) == text` (tested) |
| 132–140 | `_parts_path`, `_load_parts` | Sidecar file mapping first id → all ids; a missing/corrupt file means "no parts" |
| 143–168 | `store_output` | Adds a `tool_call` + `tool_result` pair per part (the engine pairs results with calls). A replayed tool-call id (resumed session) gets a `#n` suffix instead of failing. Part ids `call#p1…`. The parts map is written atomically (temp file, 0600, `os.replace`). Returns the first id, which the ref uses |
| `owner_id` | `owner_id` | Map any part's id to the first id of its output, so a search hit in part 3 still names (and restores) the whole output |
| `restore_output` | `restore_output` | Map to the owner id, then join all parts, or return the single entry |
| 177–193 | `prune` | Delete sessions (and every sidecar) older than N days; 0 disables |
| 196–197 | `_clip` | Cut long lines to `width` with `…` so one minified line cannot fill the gist |
| 200–205 | `HIGH_RE`, `LOW_RE` | Severity words. High: error, exception, traceback, fatal, panic, failed, denied, timeout, HTTP 5xx, assert. Low: warning, deprecated, retry, not found, skipped |
| 206–207 | `_HEX`, `_NUM` | Patterns for ids and numbers |
| 210–212 | `template` | A line's *shape*: ids → `<id>`, numbers → `#`. 10,000 near-identical lines collapse into one shape |
| 215 | `CONTEXT_AFTER = 3` | Lines shown after a unique error |
| 218–240 | `_signal_section` | Groups error/warning lines from the middle by shape, ranks **errors first, then rarest first**, shows the first line of each group with its line number and count. A unique error also shows the next 3 lines, which usually carry the cause. **Why rarest first:** a single root-cause line hides among thousands of repeated errors; this is what the quality A/B showed working (`quality_root_cause`, 2/8 → 8/8 under 4 turns) |
| 243–254 | `_shape_section` | The 6 most common line shapes with counts: tells the model what the bulk of the output *is* without showing it |
| 257–284 | `_json_gist` | JSON output gets a structure summary instead of head/tail: keys, array lengths, one sample record, value distributions for fields with ≤ 8 distinct values. **Why:** the head of a 2 MB JSON export is just the first records |
| 287–305 | `gist` | JSON → `_json_gist`; short text → unchanged; otherwise first 15 lines, signal section, shape section, last 20 lines |
| 308–337 | `delta` | Change report between two runs of the same command (counts of unchanged/gone/new lines, up to 40 new and 15 gone lines, last 5 lines). Returns `None` when more than 60% changed — then a normal gist is more useful. **Why:** re-running tests after a fix is common; the model needs only what changed |

### 4.8 `scripts/nc_hook.py` (299 lines) — the hook

| Lines | Code | What and why |
|---|---|---|
| 1–13 | docstring | The four entry points (PreToolUse wrapper, PostToolUse, SessionStart, `--emit`) and **the contract: never break Claude Code.** Any problem → exit 0, no output → original output kept. Replace only after the full text is saved |
| 8–15 | imports | Standard library only, so the hook starts fast |
| 17–18 | `sys.path.insert` + `import nc_store` | Import the sibling module however Claude Code invokes the script |
| 22 | `WRAP_MARK` | A comment placed inside wrapped commands, so a command is never wrapped twice and PostToolUse ignores it |
| 23 | `TOOL_PREFIX` | Full MCP tool name prefix, used in the instructions written into the gist |
| 24 | `SKIP_TOOLS` | Read/Edit/Write/Notebook/TodoWrite/ExitPlanMode are never shrunk: the model edits against exact text |
| 27–52 | `tool_text` | Extract text from any tool's response shape: plain string; MCP content blocks (only if *all* are text — never drop an image); Bash `stdout`+`[stderr]`; Grep/WebFetch keys; Glob file lists; else JSON |
| 55–63 | `log_stats` | Append sizes only (never content) to `<session>.stats.jsonl`, 0600; failures ignored |
| 66–81 | `post_tool_use` | Skip listed tools, our own MCP tools (no loops) and wrapped Bash (already handled). Call `shrink`; the tool-use id is the call id (fallback built from pid). Returns `updatedToolOutput` |
| 86 | `DISPLAY_CMD` | Commands whose output *is* content the model asked to read (`cat`, `head`, `sed -n`, `diff`, `git diff/show`, …) |
| 87 | `CODE_LINE` | Line starts typical of source code in common languages |
| 88 | `PERSIST_LIMIT_CHARS = 30_000` | Above this Claude Code shows only a 2 KB preview, so a gist is always better there |
| 91–95 | `looks_like_code` | > 25% of the first 400 non-empty lines look like code → it is code |
| 98–99 | `_cmd_index` | Path of the command → entry map |
| 102–172 | `shrink` | Core decision (below) |
| 175–209 | `pre_tool_use` | The wrapper (below) |
| 212–228 | `emit` | Runs *inside* the wrapped command: read the captured file and the original command, `shrink`, print the gist or the original text. Any exception → print the original text (fail open) |
| 231–232 | `PLUGIN_ROOT`, `DELEGATE` | Delegation to the investigator subagent is on only if `agents/investigator.md` exists — true only in the extras variant |
| 233–238 | `DELEGATE_NOTE` | Session-start instruction used by that variant |
| 241–252 | `engine_available` | `quick=True`: `find_spec` only (runs before every Bash call, must be cheap); otherwise a real import |
| 255–258 | `SETUP_NOTE` | Message telling the user how to install the engine |
| 261–269 | `session_start` | Prune old sessions. Engine missing → `systemMessage` (shown to the **user**, costs no model tokens). Variant → `additionalContext` with the delegation note |
| 272–295 | `main` | `NUTCRACKER_DISABLE=1` → do nothing, but a wrapped command still prints its output. `--emit` mode for the wrapper. Otherwise read the JSON payload, dispatch by `hook_event_name`, print the result. **Every exception is swallowed** (`NUTCRACKER_DEBUG=1` prints it to stderr) |

**`shrink` step by step (L102–172):**

| Lines | Step | Why |
|---|---|---|
| 108 | `approx_tokens = len(text) // 4` | Cheap estimate; exactness is not needed for a threshold |
| 109–111 | below half of `NUTCRACKER_MIN_TOKENS` (default 4000 → 2000 tokens ≈ 8 KB) → pass through | Small output is cheaper to show than to summarize |
| 112–113 | ≤ 30 KB and a display command or code → pass through | The model asked to read that file; a gist would make it read again |
| 114–115 | session path; command key | The key identifies reruns |
| 116 | `with store.locked(path)` | Read-modify-write under the lock |
| 117–122 | load the command index; previous entry id for this command | For a change report |
| 123–124 | new command and below the full threshold → pass through | Reruns get the lower threshold (a delta is useful even for medium output) |
| 125–126 | load engine, `store_output` | **Store first**, so the full text exists before anything is replaced |
| 127–132 | restore the previous run's text | For the delta; failure just means no delta |
| 133 | `ctx.save` | Atomic write of the session file |
| 134–138 | update the command index atomically | Next rerun finds this entry |
| 140–146 | ref, line count, instructions | Tells the model exactly how to get details |
| 147–153 | delta if possible | Header names both refs |
| 154–167 | otherwise a gist | Header states plainly that this is a GIST and the middle is not shown, so the model does not mistake it for the full output |
| 168–170 | if the replacement is ≥ 80% of the original → pass through | Not worth it |
| 171–172 | log sizes, return | |

**`pre_tool_use` step by step (L175–209):**

| Lines | Step | Why |
|---|---|---|
| 182–183 | only Bash; `NUTCRACKER_WRAP_BASH=0` disables | Escape hatch |
| 184–185 | engine not found → do not wrap | Nothing could be stored; the user gets the session-start notice instead |
| 186–189 | skip empty, background and already-wrapped commands | Background output is read later by Claude Code; double wrapping would nest |
| 190–192 | safe session id, safe call id, capture file path | Names cannot contain shell metacharacters |
| 193–196 | write the original command to `<out>.cmd` | `emit` needs it for the rerun key |
| 197 | `gist_cmd` | `python nc_hook.py --emit <out> <sid> <call>`, every part `shlex.quote`d |
| 198–199 | `finish` | Run emit (or `cat` the raw file if emit fails), then delete the temporary files |
| 203–207 | the rewritten command | `exec 198>&1 199>&2` saves the real stdout/stderr; an **EXIT trap** prints the output if the user's command calls `exit` (before 0.6.1 such output was lost); `{ … } > out 2>&1` runs the command **in the same shell** so `cd`/`export` persist; the trap is removed on the normal path; `(exit $__nc_rc)` restores the original exit code. Single quotes inside `finish` are escaped for the trap string |
| 208–209 | return `updatedInput` without a permission decision | The user's normal permission rules still decide whether the command runs |

### 4.9 `scripts/nc_mcp.py` (215 lines) — the MCP server

| Lines | Code | What and why |
|---|---|---|
| 1–6 | docstring | No SDK dependency: newline-delimited JSON-RPC 2.0 over stdio. Read-only; the hook is the only writer and saves atomically, so readers never see half a file |
| `_plugin_version`, `SERVER_INFO` | | Name and version reported at `initialize`, read from `plugin.json` so it can never drift |
| 18 | `DEFAULT_PROTOCOL` | Used if the client does not send one |
| 19 | `MAX_CHARS` (20,000) | Cap on any tool answer, so restoring cannot flood the context it is meant to protect |
| 21–69 | `TOOLS` | Three tool definitions with JSON schemas. Descriptions steer the model to line ranges and grep rather than full restores |
| 71–81 | `_cache`, `engine_for` | Cache loaded sessions keyed by modification time: repeated greps do not reload a multi-MB file; a new save invalidates the cache |
| 84–90 | `stored_text` | Ref → text, refusing quarantined entries |
| 93–96 | `cap` | Truncate with a note asking for a narrower range |
| 99–106 | `restore_context` | Clamp the requested range, number every line (so the model can cite and ask for nearby lines) |
| 109–129 | `grep_context` | Case-insensitive regex; a bad pattern returns an error message, not a crash; context 0–10 lines, 1–200 matches; overlapping windows merged, gaps marked `--`, match lines marked `:` and context lines `-` (like `grep -n`) |
| `search_context` | | Engine search across all stored output of a session; hits are mapped to their owner output (`owner_id`) and de-duplicated; returns refs and snippets |
| 150–162 | `log_call` | Sizes only, next to the session file; never fails a call |
| 165 | `HANDLERS` | Tool name → function |
| 168–195 | `handle` | `initialize` (echo the client's protocol version), `ping`, `tools/list`, `tools/call`; notifications get no reply; expected errors → `isError: true` with a message; any other exception is caught so the server stays alive |
| 198–211 | `main` | One JSON message per line; parse errors answered with JSON-RPC `-32700`; flush after each reply |

### 4.10 `engine_patch/` and `extras/`

* `engine_patch/nutcracker_ai-0.4.0-cp310-abi3-manylinux_2_34_x86_64.whl` — the engine for Linux x86_64, found by
  `setup.py` through `--find-links`. **Why:** the engine is not on PyPI yet; this makes setup work offline on the
  most common platform. `build.sh` replaces it only when its contents change.
* `engine_patch/outcome-placeholders.patch` — an experimental engine change (placeholders that keep a tool
  result's outcome). Measured **+82.6% cost** in the agent-loop benchmark, so it is not applied by default.
* `extras/variant_with_agent/` — a full copy of the plugin plus `agents/investigator.md`, a Haiku subagent the main
  model can delegate log digging to. Measured **+10.9% cost and 0 delegations in 9 sessions**, so it is opt-in only.
  Its scripts must stay byte-identical to the main ones (`check_release.py`); the agent file alone switches
  `DELEGATE` on.

---

## 5. The engine (`nutcracker-engine-src/`)

### 5.1 Ideas

The engine stores a model's history **immutably** and computes what to send under a token budget (a *view*).
Nothing is deleted: cleared tool results become placeholders, old turns can be replaced by summaries, and anything
can be restored and verified against its SHA-256 digest. Untrusted content (tool output, documents) is wrapped and
can never become a system prompt; `quarantine` removes an entry and everything derived from it. **Why the plugin
uses it:** durable, verified storage of tool output with search, without writing a store from scratch. **Why only
part of it:** Claude Code owns its own message list; the view-building half is for people writing their own agent
loops (`ab/agentloop.py` measured that half, and the small-budget mode cost more, §9).

### 5.2 Rust crates (`crates/`) — layered from pure types to the Python binding

| Crate | Files | Role | Why it is separate |
|---|---|---|---|
| `context-domain` | `ids.rs`, `digest.rs`, `item.rs`, `version.rs`, `head.rs`, `events.rs`, `scope.rs`, `errors.rs` | Framework-free types: UUIDv7 ids (one type per kind so they cannot be mixed), the frozen digest format `ctxeng.digest.v1` (length-prefixed fields, SHA-256), items, versions, events, tenant/actor scope, error codes with no payload in their text | The vocabulary every other crate shares; no I/O, easy to test |
| `context-application` | `ports.rs`, `clock.rs` | Interfaces (ports) for repositories and units of work; an injectable clock | Business logic depends on interfaces, not storage; time is testable |
| `context-memory` | `repository.rs` | In-memory transactional repository: all-or-nothing publication, idempotency | The concrete store behind the ports |
| `context-audit` | `lib.rs` | Local persistent audit/outbox file with an OS lock, one owner per file | Tamper-evident record of content changes, optional |
| `context-ledger` | `lib.rs` | Bounded, deterministic usage ledger and best-effort telemetry | Accounting without becoming a billing system |
| `context-auth` | `lib.rs` | In-process, fail-closed authorization and pinned agent hand-offs | Explicit trust boundary between agents |
| `context-assembly` | `lib.rs` | Deterministic planner: given candidates and a budget, decide what fits | Pure function, testable without a repository |
| `context-manager` | `engine.rs` (`ContextManager`, every change through `apply(Op)`), `model.rs` (roles, kinds, trust, policy), `view.rs` (what `build` returns and why), `search.rs` (keyword + cosine + graph + optional vectors, fused), `redundancy.rs` (DEFLATE ratio as a repetition signal), `tokens.rs` / `tokenizer.rs` (estimate / exact tiktoken counts), `tail_metrics.rs`, `error.rs` | **The engine.** One rule: every change goes through `apply`, which validates, stores and appends to the journal; save/load replay the journal, so every session is explainable as an ordered list of events | Core logic |
| `context-python` | `lib.rs` | PyO3 binding; converts types only, outputs JSON for the Python layer; releases the GIL for heavy calls | Keeps Python concerns out of the core |

Each crate has `tests/*_contract.rs` that pin its public behaviour (`manager.rs` alone has 1,496 lines of tests).

### 5.3 Python package (`python/nutcracker_ai/`)

| Module | Role |
|---|---|
| `__init__.py` | Public API exports |
| `engine.py` | `NutCracker`: `add`/`user`/`assistant`/`tool_call`/`tool_result`/`document`, `correct`, `quarantine`/`release`, `pin`, `supersede`, `compact`/`compact_with`/`compact_oldest`, `search` and tool definitions for models, `build` (the view), `request` (provider-shaped request), `check`/`calibrate` (exact counts from the provider), `restore`/`versions`/`history`, `save`/`load`. The plugin uses `tool_call`, `tool_result`, `restore`, `get`, `search`, `save`, `load` |
| `aio.py` | `AsyncNutCracker`: same API for asyncio, heavy calls in worker threads |
| `types.py` | Immutable result objects (entries, views, hits) |
| `errors.py` | Exceptions with stable codes (`DuplicateToolCallIdError` is used by the plugin) |
| `profiles.py` | Known model facts (window sizes, defaults) |
| `providers.py` | View → Anthropic / Google / OpenAI request shapes |
| `counters.py` | Ready-made token counters |
| `summarizers.py` | Summarizer callables for `compact_with` (Claude, Gemini first) |
| `extractors.py` | Search-key extractors |
| `diagnostics.py` | `why_missing`, alerts: why a fact is not in a view |
| `signals.py`, `tail_metrics.py`, `timeparse.py`, `reading.py` | Optional content signals, tail diagnostics, relative time ranges, evidence formatting |
| `integrations/` | LangChain, LlamaIndex, mem0, JSON-action agents |

### 5.4 Evaluations, examples, schemas, gate

* `evals/adversarial.py` — tries to break the safety controls (wrapper breakouts, untrusted content becoming
  instructions); output `docs/evidence/adversarial_results.json`, which the release gate requires.
* `evals/agent_bench.py` — seeded 300-turn session with planted facts; recall vs budget and cached cost.
* `evals/nutbench/` — task generator, runner (configurations × tasks, search ablation, caching cost), robustness
  (error paths must not crash), scale (CPU/memory/latency), live A/B against real providers, a fake embedder.
* `evals/longmemeval/` — retrieval-stage evaluation on LongMemEval-format data (plus an offline generator).
* `examples/agent_loop.py` — runnable demo with no API key.
* `schemas/` — JSON schemas for evaluation cases and stage execution records.
* `tests/fixtures/` — digest canonicalisation cases and twelve v0.3 sessions with expected views, so old saved
  sessions keep loading identically.
* `tools/release_gate.py` — refuses to publish if the licence is not MIT, `dist/` is stale, evidence is missing, or
  artifacts are wrong; prints a JSON `RELEASE_GATE_FAILED` alert.
* `docs/` — `DESIGN.md` (the full architecture, 2,387 lines), `ENGINEERING.md`, `FINAL_REPORT.md`, contracts
  (canonicalisation, errors, evaluation, inspection, security), research notes, ADR-0001, current benchmark
  evidence. Milestone notes were moved to git history on 2026-11-18.

---

## 6. The measurement harness (`nutcracker-claude-code/ab/`)

**Why it exists:** token-saving advice is cheap to give and rarely measured. Every claim in this project comes from
real Claude Code sessions run by this harness.

| File | What and why |
|---|---|
| `run_ab.py` | Runs each (task, seed) in a fresh temp directory once per arm: A = no plugin (`NUTCRACKER_DISABLE=1` too), B = `--plugin-dir`, C… = other plugin versions (`--arm C=path`). Arm order rotates per pair against drift. `--setting-sources project,local` ignores the user's own settings in all arms. Per-session and total budget caps reserve the worst case before starting a session. Each row records cost, tokens, turns, gist/MCP signals, and **validity**: a crash, a contaminated baseline (plugin active in A) or an undetected plugin in B makes the pair invalid instead of counted. `--only-arm` runs a single arm (difficulty pilots that never see the plugin), `--resume` continues a run |
| `streamparse.py` | Parses `claude -p --output-format stream-json` into turns, tokens (deduplicating streamed usage), tool calls, subagent calls, plugin signals |
| `report.py` | Paired cost analysis: bootstrap 95% CI of per-pair change; **verdict rule fixed before data**: PASS = CI below 0, success non-inferior (margin 1 pair), ≥ 10 pairs; FAIL = CI above 0 or success inferior; else INCONCLUSIVE. `--pair B,C` compares two plugin arms |
| `quality.py` | Paired *success* analysis: exact McNemar test; BETTER / WORSE / NO DIFFERENCE SHOWN at p < 0.05 |
| `tasks.py` | `Task` (setup → secret answer kept outside the agent's directory, prompt, checker, reference solver) and the **basic** suite (failing test among 60 modules, incident log, API filter, config needle, build warning). `suites()`, `find_task()` |
| `tasks_hard.py` | **hard**: repeated runs, several needles, outputs that one grep cannot skip |
| `tasks_long.py` | **long**: all five basic tasks in one session, so history piles up (the batching lever) |
| `tasks_huge.py` | **huge**: outputs over 1 MiB (2.2–4.4 MB) with the answer in the middle third (0.7.0) |
| `tasks_quality.py` | **quality**: one quiet root cause behind loud decoys, a two-level build cascade, a control without error words. Data ships as a gzip blob so the answer is never readable in source |
| `agentloop.py` | The engine in its *own* agent loop (not Claude Code): A = Claude Code-like loop with 2 KB previews, B = engine-managed messages, C = engine + gist |
| `fake_claude.py` | Offline stand-in for the CLI, so the harness itself is tested without spending money |
| `PREREG*.md` | Rules written **before** each confirmatory run: design, seeds, primary question, verdict, what would count against the plugin |

`ab_results/<run>/` holds `results.jsonl` (one row per session), `report.md`/`summary.json`, `meta.json` (model,
Claude Code version, arms, budget) and `streams/` (complete session logs) — enough to re-check every number.

---

## 7. Tests

| Suite | Count | What it protects |
|---|---|---|
| `nutcracker-claude-code/tests/test_plugin.py` | 23 | Runs the hook and MCP server as subprocesses with real JSON payloads: small output passes through, skipped tools untouched, gist + ref for large output, restore/grep/search, parallel hooks lose nothing, repeated tool ids still stored, broken input fails open, pruning, the wrapper keeps `cd`/exit codes, survives `exit`, skips background, still prints when disabled, reruns give deltas, unique errors keep their next lines, > 1 MiB stored in parts, launcher choice, session-start notice, setup |
| `nutcracker-claude-code/tests/test_ab_harness.py` | 27 (13 functions; the checker test runs once per task in every suite, quality included) | Checkers reject the untouched fixture and accept the reference; crashes are invalid; contaminated baselines invalid; resume; verdict rules; budgets; `/nutcracker:quick` routes to Haiku |
| Engine Python `python/tests/` | 157 (+9 skipped, + opt-in live) | API, fidelity, memory features, audit fixes, integrations against official SDK request types, search, tail metrics |
| Engine Rust `crates/*/tests/` | contract suites per crate | Domain, transactions, audit, ledger, auth hand-offs, assembly planner, manager |

---

## 8. Repository tooling, build and CI

### 8.1 `build.sh` (95 lines)

| Lines | What and why |
|---|---|
| 10 | `set -euo pipefail` — stop at the first failure, including inside pipes |
| 12–17 | Paths; a dedicated venv (`~/.nutcracker-venv`) so the build never touches system Python |
| 19–27 | Options `--skip-engine` (plugin-only change), `--no-zip`, `--help` |
| 29–30 | `step` prints a bold header, `fail` prints red and exits |
| 33–34 | Create the venv once; install `pytest`, `maturin` |
| 37–38 | Rust tests for the whole workspace except the binding (built by maturin) |
| 41–43 | Build the release wheel, after removing old ones so `ls` picks the new one |
| 46–47 | Force-reinstall the wheel, then install any missing dependencies |
| 50 | Engine Python tests against the installed wheel |
| 53–66 | Copy the wheel into `engine_patch/` **only if its contents changed** (ignoring SBOM and RECORD, which differ every build) so git does not see a new 5 MB binary each time |
| 70–71 | `check_release.py` and `evidence.py --check` |
| 74 | Plugin tests |
| 76–82 | `claude plugin validate` for the plugin and the marketplace, if the CLI is installed |
| 84–93 | Read the version, clean caches, zip as `nutcracker-claude-code-<version>.zip` |

### 8.2 `tools/`

| Script | What and why |
|---|---|
| `check_release.py` | Versions agree in both plugin manifests, the marketplace and the CHANGELOG; extras scripts identical to the main ones; with `--tag`, the tag equals the version and its CHANGELOG section has no TODO. **Why:** a release with mismatched versions installs the wrong thing |
| `bump_version.py` | `plugin\|engine X.Y.Z\|patch\|minor\|major "title"` updates every version location, adds a CHANGELOG stub and creates `docs/presentations/<tag>/` |
| `evidence.py` | Builds `EVIDENCE.md` from `ab_results/`: headline levers, every A/B run, the quality section, agent-loop runs; sessions de-duplicated across merged runs; `--check` for CI |
| `make_proof_pdf.py` | Evidence PDF: lever chart, forest plot of CIs, tables, the release's case (reportlab + matplotlib, colour-blind-checked palette) |
| `cases.py` | Reads session streams and turns them into step-by-step cases (what the model ran, what it saw, cost, turns) → `CASE_STUDIES.md` + PDF |
| `project_index.py` | Builds `docs/report/CODE_INDEX.md` from the source; `--check` for CI |
| `pnl.py` | Per-session profit and loss: pairs every session with its twin, counts cheaper/dearer, net spend change per lever and model → `docs/investors/` (JSON + 3 CSV); `--check` for CI |

### 8.3 GitHub Actions

| Workflow | Trigger | Jobs and why |
|---|---|---|
| `ci.yml` | every PR, push to main | `repo-checks` (versions, evidence index, code index); `engine-rust` (fmt, clippy `-D warnings`, tests); `engine-python` (3.10 = lowest supported, 3.13, 3.14; source release gate, wheel, tests, adversarial eval); `plugin` (Linux and macOS: build engine, plugin tests). `concurrency` cancels superseded runs; `permissions: contents: read` |
| `plugin-release.yml` | tag `plugin-v*` | Tag must match the version; build engine; plugin tests; zip; `gh release create` with that version's CHANGELOG section as notes |
| `engine-release.yml` | tag `engine-v*` | Same checks; wheels for 5 platform targets + sdist; release gate on sources and artifacts; `twine check`; tests against the installed wheels; publish to PyPI with trusted publishing (no stored token) |

---

## 9. Documents and evidence

| File | Role |
|---|---|
| `docs/evidence/EVIDENCE.md` | Generated. 655 sessions, $8.92. The only source numbers may be copied from |
| `docs/feasibility/FEASIBILITY_REPORT.md` | The verdict (technically feasible; economically the big levers are routing and batching), evidence table, why the plugin's own saving is small, 0.7.0 results, the quality test (§4b), risks, recommendation, release history |
| `docs/presentations/README.md` | Five rules: numbers only from EVIDENCE.md, say what failed, name the sample, one idea per slide, every presentation has a real case |
| `docs/presentations/TEMPLATE.md` | Marp template for the next release |
| `docs/presentations/plugin-v0.7.0/` | `deck.md` (Marp), `nutcracker-proof-v0.7.0.pdf`, `CASE_STUDIES.md`, `case-studies-v0.7.0.pdf` (release-day snapshot: 472 sessions) |
| `docs/report/` | This report and the generated code index |
| `nutcracker-claude-code/README.md`, `CHANGELOG.md` | User guide; every release with its measured result |
| `README.md`, `VERSIONING.md` | Landing page; release rules |

Measured results in short: routing to Haiku 8.9× cheaper; batching −47% to −49%; gists −6.0% on Sonnet (PASS), no
effect on Haiku; 0.7.0 vs 0.6.1 on > 1 MiB output −13.5% (PASS), vs no plugin +1.6% (parity); small context
budgets +83–90% (negative); investigator subagent +10.9% (negative); correctness: equal with enough steps, 5/24 →
11/24 under a 4-turn limit (p = 0.07, not significant).

---

## 10. Problems found while writing this report — all fixed in 0.7.1

Reading every part produced six findings. None crashed a session (the fail-open design held). All six are fixed:

| # | Where | Finding | Fix | Verified by |
|---|---|---|---|---|
| 1 | `nc_store.locked` | `fcntl` does not exist on Windows: every store failed and the plugin silently did nothing there | `msvcrt.locking` on Windows, `fcntl.flock` elsewhere | `test_lock_is_exclusive_and_released` (a second process is blocked while held, free after); Windows CI job added, non-blocking until it has passed |
| 2 | `nc_mcp.search_context` | A hit in a later part of a > 1 MiB output named that part; restoring it returned only that part | `nc_store.owner_id` maps parts to their output; hits de-duplicated; any part id restores the whole output | `test_search_hit_in_a_later_part_names_the_whole_output` |
| 3 | `nc_mcp.SERVER_INFO` | Reported version 0.6.0 | Read from `plugin.json` | `test_mcp_server_reports_the_plugin_version` |
| 4 | `nc_hook.py` docstring | Did not mention the PreToolUse wrapper, the main mechanism | Docstring lists all four entry points | review |
| 5 | `engine.rs` | Doc comment for `struct Slot` sat above `GIST_MAX` | Moved to `Slot` (`cargo fmt --check` passes) | `CODE_INDEX.md` now attaches it correctly |
| 6 | `ab/tasks.py`, `tasks_hard.py`, `tasks_huge.py` | Data-printing task scripts contained the answer in readable source | `sealed(setup, script, argsets)`: after setup, the script's exact output (and usage errors) is recorded in a gzip blob and the script becomes a printer | For two seeds of all six tasks: output byte-identical to the generator, no answer in the source, empty answer fails, reference solver passes. Earlier runs stay comparable; no earlier session had read an answer from a script |

## 11. Configuration reference

| Variable | Default | Used in | Effect |
|---|---|---|---|
| `NUTCRACKER_HOME` | `~/.nutcracker` | store, run.sh, setup | Where sessions and the venv live |
| `NUTCRACKER_PYTHON` | — | run.sh | Python to run the scripts with |
| `NUTCRACKER_DISABLE` | — | hook | `1` = plugin does nothing (wrapped commands still print) |
| `NUTCRACKER_WRAP_BASH` | `1` | hook | `0` = no PreToolUse wrapper |
| `NUTCRACKER_MIN_TOKENS` | `4000` | hook | Gist threshold (half of it for reruns) |
| `NUTCRACKER_GIST_HEAD` / `_TAIL` / `_SIGNALS` | 15 / 20 / 12 | hook | Gist sizes |
| `NUTCRACKER_RETENTION_DAYS` | `7` | hook | Prune age; `0` keeps everything |
| `NUTCRACKER_RESTORE_MAX_CHARS` | `20000` | MCP | Cap on tool answers |
| `NUTCRACKER_TOOL_PREFIX` | `mcp__plugin_nutcracker_nutcracker__` | hook | Tool names written into gists |
| `NUTCRACKER_DEBUG` | — | hook | `1` = print swallowed errors to stderr |
| `NUTCRACKER_VENV` | `~/.nutcracker-venv` | build.sh | Build venv |

---

## 12. Keeping this report true

* `CODE_INDEX.md` is regenerated by `python tools/project_index.py`; CI and `build.sh` run `--check`, so a new or
  renamed function fails the build until the index is updated.
* Numbers in §1 and §9 come from `docs/evidence/EVIDENCE.md`, which has the same check.
* When a file is added or a design decision changes, update the matching row in §2–§8 in the same pull request.
