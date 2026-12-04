<<<<<<< HEAD
# Nutcracker for Claude Code — v0.8.0
=======
# Nutcracker for Claude Code — v0.7.1
>>>>>>> release/plugin-v0.7.0

A Claude Code plugin and test bench built on the Nutcracker context engine. It keeps large command output
out of Claude's context, routes routine requests to a cheaper model, and comes with an A/B harness that
measures cost and task success in **real** Claude Code sessions. Every claim below comes from those runs
(about 400 sessions, $7.97 in total, provider-reported usage; raw data in `ab_results/`).

## What saves money, measured

| Lever | Saving | Evidence |
|---|---|---|
| **1. Send routine requests to Haiku** (`/nutcracker:quick …`) | **8.9× cheaper** | same 9 tasks, same seeds: Sonnet $1.003 vs Haiku $0.113, 27/27 solved by both |
| **2. Batch related requests into one session** | **−49% (Sonnet), −47% (Haiku)** | 5 jobs in 1 session vs 5 sessions, n=3 each, 3/3 solved; opening a session alone writes ~5.3k tokens to cache = 36% of a short Sonnet session |
| **3. The plugin's output gists** (Sonnet) | **−6.0%** (95% CI −10.7% … −1.7%) | pre-registered A/B, 27 pairs, 27/27 vs 27/27 |
| The plugin's output gists (Haiku) | none shown (+2.8%, CI −5.9% … +11.5%) | pre-registered A/B, 27 pairs |
| Forcing a small context budget (engine) | **costs +83–90%** | model works in 2.3× more turns |
| Telling the model to delegate to a Haiku subagent | **costs +10.9%** | it never delegated (0 calls) |

Where a short Sonnet session's money goes: cache writes 59%, cache reads 23%, output 18%, uncached input ~0%.
Each API call costs about $0.008 on Sonnet, so **the number of turns is the multiplier**.

### Writing regular messages that cost less

1. **Pick the model per request.** Routine fixes, log digging, data filtering, lint loops: `/nutcracker:quick <request>`
   (runs on Haiku even inside a Sonnet session; checked). Keep Sonnet/Opus for design, subtle bugs, unfamiliar code.
2. **One session for related work.** Don't open a new `claude -p` / new chat per small request; list the jobs
   together ("do A, then B, then C"). The session-start cost is paid once, and the shared prefix is read from cache
   at 1/25 of the write price.
3. **Say the whole job and how to check it in one message** ("fix X; done when `python run_tests.py` passes;
   don't edit tests"). Fewer clarifying and verifying turns. *(Follows from the turn-cost data; not tested separately.)*
4. **Ask for actions, not explanations**, when you don't need the explanation: output tokens are 5× the input
   price and are written to cache again on the next turn. *(Follows from the price data; not tested separately.)*
5. **Don't shrink the context to save money.** With prompt caching, keeping an old token costs 0.1× input per
   turn; an extra turn costs far more. Context limits are for capacity, not savings.

## What's in the box

```
.claude-plugin/plugin.json   plugin manifest (v0.7.1)
hooks/hooks.json             PreToolUse (Bash wrapper), PostToolUse (other tools), SessionStart (cleanup)
.mcp.json                    stdio MCP server: grep_context / restore_context / search_context
commands/quick.md            /nutcracker:quick — run a routine request on Haiku
commands/setup.md            /nutcracker:setup — one-time engine install
commands/doctor.md           /nutcracker:doctor — read-only engine and interpreter check
commands/savings.md          /nutcracker:savings — retained output reductions and estimated USD value
scripts/run.sh               picks the Python with the engine (NUTCRACKER_PYTHON, setup venv, python3)
scripts/setup.py             installs the engine into ~/.nutcracker/venv
scripts/nc_savings.py        standalone savings report; setup also installs ~/.nutcracker/savings.py
scripts/nc_ledger.py         persistent size-only savings history, separate from stored output retention
skills/guide/SKILL.md        Claude's guide to the plugin, commands, and troubleshooting
scripts/nc_hook.py           the hooks: wrap Bash, gist large output, deltas for reruns, stats
scripts/nc_store.py          session store on the Nutcracker engine, refs, locking, gist, delta
scripts/nc_mcp.py            dependency-free MCP server (JSON-RPC over stdio)
ab/                          A/B harness for real Claude Code sessions + agent-loop benchmark
  run_ab.py  report.py  streamparse.py  tasks.py  tasks_hard.py  tasks_long.py  agentloop.py  fake_claude.py
  PREREG.md  PREREG_HAIKU.md  PREREG_V05.md   test plans fixed before data
engine_patch/                engine change: "how it ended" placeholders (patch for 0.4.0 + built wheel)
extras/                      investigator subagent + a plugin variant that loads it (measured: not useful)
tests/                       hook, MCP, installer, savings-report, harness, checker, and budget tests
ab_results/                  every report, results.jsonl and raw stream from every run
```

## Install

### 1. Install prerequisites

Install [Python](https://www.python.org/downloads/) 3.10 or newer, and the client(s) you intend to use:
[Claude Code installation](https://code.claude.com/docs/en/setup) and/or
[Codex CLI installation](https://developers.openai.com/codex/quickstart/). Sign in to the client normally.
Nutcracker does not require its own API credentials. For Claude Code on Windows, install Git for Windows
and make Git Bash's `sh` available on PATH. Open a new terminal after installing prerequisites.

Check Python and your chosen clients:

```text
python --version
claude --version
codex --version
```

Only check clients you installed. Use `python3` on macOS/Linux or `py -3` on Windows if `python` is unavailable.
Windows x64, macOS Intel/Apple Silicon, and glibc Linux x64/ARM64 have release wheels. Alpine/musl and Windows
ARM64 are not currently release targets. No Rust compiler is needed on supported release targets.

### 2. Run the installer for Claude Code and Codex

After the repository is public and a new plugin release has completed, run in a terminal:

```bash
python -c "import urllib.request; exec(urllib.request.urlopen('https://raw.githubusercontent.com/morgalut/nutcracker_0.6.1/main/install.py').read())"
```

Use `python3` on macOS/Linux or `py -3` on Windows if `python` is unavailable. Requires Python 3.10+ and an
installed Claude Code and/or Codex CLI. Claude Code's Windows hooks also require Git Bash (`sh` on PATH).
This supports Windows x64, macOS Intel and Apple Silicon, and glibc Linux x64/ARM64. Setup installs prebuilt
packages; users do not need Rust. Each plugin release builds and tests these five targets before publishing.

The installer detects available clients, installs the engine in `~/.nutcracker/venv`, and configures them.
Claude Code gets the plugin through a local `nutcracker-download` marketplace; Codex gets the `nutcracker`
skill in `~/.agents/skills/nutcracker` and a stdio MCP server. Codex uses the skill's command wrapper for verbose
commands, with its usual shell permissions. It does not automatically intercept unrelated tool calls.
Restart the client(s), then ask Codex to use `$nutcracker` for verbose tests/builds, or let skill discovery select it.
Rerun the installer to update. Downloads and the engine stay under `NUTCRACKER_HOME` (default `~/.nutcracker`).

From a checkout, to select a client or test without publishing:

```bash
python install.py --source nutcracker-claude-code --client both
# Or --client claude / --client codex. Default: auto-detect installed clients.
```

For a pinned public release, use `python install.py --version X.Y.Z`. The public installer downloads a release
archive, so making the repository public alone is insufficient: the `plugin-vX.Y.Z` workflow must finish first.

### 3. Restart and verify

Restart Claude Code and/or Codex after the installer prints `Nutcracker installed for ...`.
In Claude Code, `/mcp` should show the Nutcracker server. For Codex, run `codex mcp list` in the terminal;
it should list `nutcracker`. Ask Codex to **use `$nutcracker` for a verbose build or test**. Claude Code's
automatic hooks shorten eligible outputs. Small outputs do not generate savings records.
Run `/nutcracker:doctor` for a read-only report of plugin version, interpreter selection, and engine importability.
The MCP server also sends startup instructions explaining gists and retrieval tools; the `guide` skill answers
questions about Nutcracker before any output has been shortened.

Then follow [Show savings](#show-savings) below. An empty report is normal before any output is shortened.

### Updating an existing installation

Rerun the public installation command, or rerun `python install.py --source nutcracker-claude-code` from the
repo root for a local installation. Restart the clients. Setup installs or refreshes both the engine and the
standalone `~/.nutcracker/savings.py` report. Users who installed before the savings command existed must
update first; a successful engine install alone cannot add commands to an older plugin copy.

### Claude Code marketplace installation

In Claude Code (terminal, desktop app or IDE):
```
/plugin marketplace add morgalut/nutcracker_0.6.1
/plugin install nutcracker@nutcracker
/nutcracker:setup
```
`/nutcracker:setup` runs once: it installs the engine into its own venv (`~/.nutcracker/venv`) and the plugin finds
it from then on; no environment variables needed. Until it is done, each session starts with a notice (shown to you,
not to the model) and the plugin stays out of the way. Restart Claude Code after setup so the MCP tools load.
Updates: `claude plugin marketplace update nutcracker`.

For an existing marketplace installation, also run `claude plugin update nutcracker@nutcracker` in the
terminal, then `/nutcracker:setup` in Claude Code and restart the client. The one-command installer instead
uses `nutcracker-download`; rerunning it refreshes that installation automatically.
On Windows, marketplace setup saves `NUTCRACKER_PYTHON` if unset; launch Claude Code from a new terminal to
pick up that environment variable. The one-command install uses an absolute interpreter in its MCP configuration.

Needs Python 3.10+. Setup tries bundled wheels, PyPI binary packages, then the matching plugin release's GitHub
wheel assets. Release archives include all five platform packages; source checkouts include a Linux x64 wheel.
`PIP_NO_INDEX=1` keeps setup offline and uses bundled wheels only. If the matching release has not been published
yet, use a native wheel from CI or build from `nutcracker-engine-src` with Rust and maturin.

From a local checkout instead: `claude --plugin-dir ./nutcracker-claude-code`. Use a specific interpreter with
`export NUTCRACKER_PYTHON=/path/to/python` (it wins over the setup venv).

### Troubleshooting installation

| Symptom | Next step |
|---|---|
| `python` is not found | Use `python3` (macOS/Linux) or `py -3` (Windows); install Python if neither works. |
| Requested client CLI is missing | Install it using the official guide above, sign in, and open a new terminal. |
| `sh` is missing on Windows | Install Git for Windows and add Git Bash to PATH, then retry. |
| No public release or no usable prebuilt engine | Publish the matching plugin release and wait for all five platform builds to pass; check network access to GitHub/PyPI. |
| `PIP_NO_INDEX=1` and no compatible bundled wheel | Use a release archive with the native wheel, or unset the offline setting if network downloads are intended. |
| `/nutcracker:savings` is unknown or `savings.py` is missing | Update the plugin, rerun setup/installer, and restart the client. |
| Savings report is empty | Check that setup succeeded, then run an eligible verbose command; Codex must use the Nutcracker wrapper. |
| Engine or interpreter seems wrong | Run `/nutcracker:doctor`; check `NUTCRACKER_PYTHON` and rerun setup as indicated. |

## Show savings

In Claude Code:

```text
/nutcracker:savings
/nutcracker:savings --input-rate 2.5
/nutcracker:savings --client claude
/nutcracker:savings --days 7
```

In Codex, ask: **“Use Nutcracker to show my savings, using an input rate of $2.50 per million tokens.”**
The installed skill runs the report with that rate. Add “for Codex only” to filter its logs.
The Claude Code command also writes `~/.nutcracker/savings-report.html`, with totals, retrieval activity,
and breakdowns by day and tool. Open that local file in a browser. Reopen frequency is an activity signal;
it does not establish task success or answer quality.

In a terminal after setup:

```bash
# macOS / Linux
python3 "$HOME/.nutcracker/savings.py" --input-rate 2.5
```

```powershell
# Windows PowerShell
py -3 "$env:USERPROFILE/.nutcracker/savings.py" --input-rate 2.5
```

From a checkout, with no installation or engine required:

```bash
python nutcracker-claude-code/scripts/nc_savings.py --input-rate 2.5
```

Options: `--client all|claude|codex` (default `all`), `--input-rate NUMBER` (USD per million input tokens),
`--home PATH` (custom Nutcracker data directory), `--days N`, and `--json` (machine-readable report).
Terminal reports are read-only by default. Add `--html` to write `NUTCRACKER_HOME/savings-report.html`,
or `--out PATH` to write HTML elsewhere. JSON remains parseable and includes the report path if HTML was requested.
The older `--model sonnet|opus|haiku` option is accepted as a label only; it does not set or detect a price.
`NUTCRACKER_HOME` selects the default data directory. If you installed with a custom data directory,
run `savings.py` from that directory and pass `--home PATH` or retain `NUTCRACKER_HOME` in the environment.
`NUTCRACKER_INPUT_USD_PER_MILLION` sets the default rate; an explicit `--input-rate` overrides it.

The report merges the persistent `savings.jsonl` ledger with retained size-only session stats, including logs
written before the ledger existed, without counting the same event twice. It prints
sessions, shortened outputs, raw output reduction, estimated tokens removed, a USD reference value, and
retrieval output added back. Invalid/partial log records are skipped and counted. No report data is uploaded.

**What the money figure means:** `(original chars - replacement chars) / 4 / 1,000,000 × input rate`.
The default `$3` is an illustrative reference rate, **not a detected model price**. Supply your own applicable
rate for Claude or Codex. Mixed-model logs have no model attribution; use separate reports/data directories
when you need different rates. The estimate values raw output reduction for **one input pass**, excludes
caching, repeated turns, retrieval costs, and output costs, and is **not measured bill savings**. Client-side
truncation can also make raw output reduction differ from provider-billed tokens. Subscriptions do not turn
this reference value into a cash refund. Retrieval output is shown separately and deducted in an additional net
reference estimate. A negative net estimate is possible when retrieval output exceeds reductions; it is not hidden.

New size-only ledger history **survives session cleanup**. Full stored output and per-session logs still expire
normally after 7 days; history from before the ledger was installed is limited to surviving legacy logs.
Date grouping uses UTC. Legacy rows without timestamps use their log file's modification time, so historical
day filters are approximate for those rows. Use `--json` to save snapshots. You can set
`NUTCRACKER_RETENTION_DAYS=0` for client processes to disable full-output cleanup too, if desired.

### Releasing (maintainers)

| What | How |
|---|---|
| Local build + tests + zip | `./build.sh` at the repo root |
| CI | `.github/workflows/ci.yml`: repo checks, engine Rust + Python, native plugin tests on Windows, macOS, and Linux |
| Plugin release | bump `plugin.json` (both copies), `marketplace.json`, CHANGELOG; push tag `plugin-vX.Y.Z` -> GitHub Release with the zip |
| Engine on PyPI | set up PyPI trusted publishing (steps at the top of `engine-release.yml`); push tag `engine-vX.Y.Z` -> wheels for Linux/macOS/Windows (x86 + ARM), tested, published |

## How the plugin works

* **Bash wrapper (`PreToolUse`).** Claude Code saves Bash output above ~30 KB to a file and shows only a 2 KB
  preview, and that path overrides `PostToolUse` replacement. The wrapper runs the command in the same shell
  (`cd`/`export` persist, exit code kept, stderr merged) and prints the full output if it is small, otherwise a gist.
  It never sets a permission decision: a denied `Bash` stays denied (checked in a real session).
* **Gist:** first and last lines; error lines ranked above warnings; similar lines grouped (`x205 …`); the lines
  after a unique error (tracebacks); the most common line shapes; JSON gets structure + value distributions.
* **Same command again** (test/lint loops): a change report against the previous run.
* **Never summarized:** `Read`/`Edit`/`Write`, file displays (`cat`, `sed -n`, `diff`, `git show` …) and code-like
  output below 30 KB — summarizing code made models re-read it (v0.4).
* **Full output is never lost:** stored in a Nutcracker session file (0600) before anything is replaced;
  reachable through the MCP tools. If anything fails, the original output passes through unchanged.

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `NUTCRACKER_MIN_TOKENS` | 4000 | outputs below this (~chars/4) pass through (reruns of the same command: half) |
| `NUTCRACKER_WRAP_BASH` | 1 | `0` turns off the Bash wrapper |
| `NUTCRACKER_GIST_HEAD` / `_TAIL` / `_SIGNALS` | 15 / 20 / 12 | lines kept from start, end, and error/warning shapes |
| `NUTCRACKER_RESTORE_MAX_CHARS` | 20000 | cap on one restore/grep answer |
| `NUTCRACKER_RETENTION_DAYS` | 7 | stored sessions older than this are deleted at session start |
| `NUTCRACKER_HOME` | `~/.nutcracker` | where sessions are stored |
| `NUTCRACKER_INPUT_USD_PER_MILLION` | 3 | illustrative savings-report input rate; override with your own rate |
| `NUTCRACKER_DISABLE` / `NUTCRACKER_DEBUG` | – | `1` turns the hooks off / prints hook errors |

## Engine change (engine_patch/)

`ClearToolResults(outcome_chars=240)`: a cleared tool result's placeholder also says how it **ended**
(first error-like line + last lines), e.g. `It ended with: "FAIL: test_x | Ran 400 tests | FAILED (failures=1)"`.
Implemented in the Rust core with correct token accounting; off by default; Rust unit tests added; the engine's
suites pass except two tests that also fail on unmodified 0.4.0. In the 8k-budget test it did not change cost
(−4%, noise), so it is a quality improvement, not a proven saving. The patch targets 0.4.0; adapt it for v5.

## Reproducing the tests

```bash
python ab/run_ab.py --dry-run                                      # plan only
python ab/run_ab.py --suite basic --model sonnet --reps 3 --total-budget-usd 2
python ab/run_ab.py --suite hard --model haiku --reps 3 --arm C=extras/variant_with_agent
python ab/report.py ab_runs/<dir> [more dirs] --out merged [--pair A,C]
python ab/agentloop.py --model claude-haiku-5-5 --suite long --arms A,B --budget 8000 --out ab_runs/loop
PYTHONPATH=<nutcracker_ai> python -m pytest -q tests               # 44 passed, 1 skipped offline
```
Success is always checked by a script against the files the agent left; expected answers are kept outside the
agent's directory. A run is excluded (and listed) if it crashed, hit an API error, had the plugin active in the
baseline, or lacked it in the plugin arm.

## All A/B results

| plugin | model | tasks | pairs | cost change (95% CI) | success A / B | verdict |
|---|---|---|---|---|---|---|
| 0.3 | Sonnet | basic | 15 | −5.6% (−14.2%, +0.8%) | 15 / 15 | inconclusive |
| 0.4 | Sonnet | hard | 20 | −0.9% (−11.0%, +8.0%) | 20 / 20 | inconclusive |
| 0.4 | Haiku | basic + hard | 54 | +4.2% (−6.3%, +14.5%) | 54 / 54 | inconclusive |
| **0.5** | **Sonnet** | basic + hard | 27 | **−6.0% (−10.7%, −1.7%)** | 27 / 27 | **pass** |
| 0.5 | Haiku | basic + hard | 27 | +2.8% (−5.9%, +11.5%) | 27 / 27 | inconclusive |
| **0.7.0 vs 0.6.1** | Haiku | huge (> 1 MiB) | 10 | **−13.5% (−28.6%, −1.1%)** | 10 / 10 | **pass** |
| 0.7.0 vs none | Haiku | huge (> 1 MiB) | 10 | +1.6% (−15.5%, +17.4%) | 10 / 10 | inconclusive |

v0.5 was the third confirmatory attempt and its changes were informed by earlier runs (stated in `PREREG_V05.md`),
so its pass deserves less weight than a first-try pass; a fresh-seed replication is the next step. v0.6 adds the
routing command and harness fixes on top of v0.5 and does not change the hook's behaviour, so the v0.5 result applies.

## Limits

* Claude Code owns its message list: inside it, the engine can only shape output as it arrives, not manage history.
* Models rarely leave large output in context on their own; that caps what any output-shrinking plugin can save.
* Tasks here are synthetic coding/ops tasks (9 + one long); results on your codebases may differ — run the harness.
* Not tested: Opus, non-Linux systems, local models.
