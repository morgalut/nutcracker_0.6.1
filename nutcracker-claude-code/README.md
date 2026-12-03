# Nutcracker for Claude Code — v0.8.0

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
.claude-plugin/plugin.json   plugin manifest (v0.8.0)
hooks/hooks.json             PreToolUse (Bash wrapper), PostToolUse (other tools), SessionStart (cleanup)
.mcp.json                    stdio MCP server: grep_context / restore_context / search_context
commands/quick.md            /nutcracker:quick — run a routine request on Haiku
commands/setup.md            /nutcracker:setup — one-time engine install
commands/doctor.md           /nutcracker:doctor — read-only health check (setup.py --check)
commands/savings.md          /nutcracker:savings — context and money saved, quality check, HTML report
scripts/nc_savings.py        builds that report from scripts/nc_ledger.py's sizes-only ledger
skills/guide/SKILL.md        what Claude reads when a user asks about the plugin
scripts/run.sh               picks the Python with the engine (NUTCRACKER_PYTHON, setup venv, python3)
scripts/setup.py             installs the engine into ~/.nutcracker/venv
scripts/nc_hook.py           the hooks: wrap Bash, gist large output, deltas for reruns, stats
scripts/nc_store.py          session store on the Nutcracker engine, refs, locking, gist, delta
scripts/nc_mcp.py            dependency-free MCP server (JSON-RPC over stdio)
ab/                          A/B harness for real Claude Code sessions + agent-loop benchmark
  run_ab.py  report.py  streamparse.py  tasks.py  tasks_hard.py  tasks_long.py  agentloop.py  fake_claude.py
  PREREG.md  PREREG_HAIKU.md  PREREG_V05.md   test plans fixed before data
engine_patch/                engine change: "how it ended" placeholders (patch for 0.4.0 + built wheel)
extras/                      investigator subagent + a plugin variant that loads it (measured: not useful)
tests/                       45 tests (hook, MCP server, harness, checkers, budget guard)
ab_results/                  every report, results.jsonl and raw stream from every run
```

## Install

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

See what it saved: `/nutcracker:savings` prints a summary and writes `~/.nutcracker/savings-report.html`
(tokens kept out of context, dollars at Opus/Sonnet/Haiku prices, how often Claude needed the full output).

Check it works: `/nutcracker:doctor` (changes nothing; its last line says OK or names the fix). Claude also knows the
plugin: ask it "what does nutcracker do?" or "why is this output shortened?" and it answers from the plugin's own
guide (`skills/guide`) and the MCP server's instructions.

The plugin is copied into Claude Code's plugin cache, so client machines need no checkout of this repository.
While the GitHub repository is private, `/plugin marketplace add` only works for people with read access
(GitHub login or `GITHUB_TOKEN` in the environment); make it public to let anyone install.

Works on Linux, macOS and Windows (Windows: install Git for Windows; Claude Code's Bash tool needs it too).
Needs Python 3.10+. Setup installs `nutcracker-ai` from PyPI, or the wheel bundled in `engine_patch/` (Linux x86_64).
Other platforms before the engine is on PyPI: build it from `nutcracker-engine-src` (`pip install maturin &&
maturin build --release`) and `pip install` the wheel into `~/.nutcracker/venv`.

From a local checkout instead: `claude --plugin-dir ./nutcracker-claude-code`. Use a specific interpreter with
`export NUTCRACKER_PYTHON=/path/to/python` (it wins over the setup venv).

### Releasing (maintainers)

| What | How |
|---|---|
| Local build + tests + zip | `./build.sh` at the repo root |
| CI | `.github/workflows/ci.yml`: repo checks, engine Rust + Python, plugin tests on Linux and macOS |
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
