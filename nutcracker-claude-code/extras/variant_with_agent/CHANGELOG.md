# Changelog

<<<<<<< HEAD
## 0.8.0 — shared output runtime

* `/nutcracker:savings` reports retained token reductions and a configurable USD reference estimate;
  setup installs a standalone `savings.py` report, and the Codex skill can run it too. Estimates explicitly
  distinguish input-token value from measured bill savings, show retrieval overhead, and support JSON export.
* Integrated the client-ready worktree: `/nutcracker:doctor`, plugin guide skill, versioned MCP startup
  instructions, interpreter relaunch for missing/old engines, and UTF-8 handling across Windows subprocesses.
* Savings history now persists in a size-only ledger independently of output retention. Reports merge legacy
  logs without duplicate events, show retrieval activity and signed net estimates, and support day filtering
  and optional HTML reports. USD estimates remain reference values, not bill savings or guaranteed lower bounds.
* One-command public installer configures installed Claude Code and Codex clients on Windows, macOS, and Linux.
* Plugin releases build and test native engine wheels on all five targets, bundle them in the archive, and attach
  them to GitHub Releases. Setup can use GitHub wheels when PyPI is unavailable; no Rust compiler is required.
* Codex integration adds a skill for verbose command capture and MCP tools for full-output retrieval.
* Windows launchers handle native paths, Python Store aliases, and UTF-8 output.
* Output capture, gists, command deltas, and retrieval share the engine's output runtime.
* When the installed engine lacks that runtime, the plugin skips output capture and setup checks for an updated engine.
=======
## 0.7.1 — fixes from the full project review (2026-11-18)
* **Fix (Windows):** session locking used `fcntl`, which Windows lacks, so on native Windows every store failed and
  the plugin silently did nothing. It now uses `msvcrt.locking` there. Windows added to CI (non-blocking until verified).
* **Fix:** `search_context` could return the ref of a *later part* of an output over 1 MiB; restoring that ref gave
  only that part. Hits now name the whole output, and any part's id restores the whole output.
* **Fix:** the MCP server reported version 0.6.0; it now reads the version from `plugin.json`.
* Hook docstring describes the PreToolUse wrapper (the main mechanism). 26 plugin tests (+3).
* **A/B harness:** data-printing task scripts (`log_incident`, `api_filter`, `config_needle`, `incident_3svc`,
  `huge_*`) are sealed after setup: same byte-identical output, but the answer is no longer readable in the source.
* Gist and wrapper behaviour unchanged from 0.7.0 (the measured version).
>>>>>>> release/plugin-v0.7.0

## 0.7.0 — install for any Claude Code user
* **New:** marketplace install (`/plugin marketplace add morgalut/nutcracker_0.6.1`, `/plugin install nutcracker@nutcracker`).
* **New:** `/nutcracker:setup` + `scripts/setup.py`: installs the engine into `~/.nutcracker/venv`; `scripts/run.sh`
  finds it, so hooks and the MCP server work without `NUTCRACKER_PYTHON`.
* **New:** when the engine is missing, the session starts with a notice to the user (`systemMessage`, no model tokens)
  and the Bash wrapper is skipped. Before, the plugin silently did nothing.
* **Repo:** `.github/workflows/` moved to the repo root (GitHub never ran the ones under `nutcracker-engine-src/`):
  `ci.yml`, `engine-release.yml` (PyPI wheels for 5 platforms), `plugin-release.yml` (GitHub Release with the zip);
  `tools/check_release.py` keeps versions and the extras copy in sync. Engine code formatted with `cargo fmt`.
* README: the old `pip install nutcracker-ai` instruction failed (not on PyPI yet); install section rewritten. 46 tests.
* **Measured** (pre-registered `ab/PREREG_V07.md`, new `huge` suite, outputs 2.2–4.4 MB, Haiku, 10 pairs): vs 0.6.1
  **−13.5% cost** (CI −28.6 … −1.1%, PASS), 10/10 vs 10/10; vs no plugin +1.6% (inconclusive). Run `v07_huge_haiku`.

## 0.6.2 — outputs over 1 MiB are summarized again
* **Fix:** the engine refuses entries over 1 MiB, so any output larger than that failed to store and passed through
  with no gist (Claude Code then showed only its 2 KB preview, and the model got no `nc:` ref). Large output is now
  stored as several entries split at line boundaries (`<session>.parts.json`); one ref still restores, greps and
  diffs the exact full text. Found in a live Haiku session: 2.88 MB log -> 3.4 KB gist, `grep_context` found the
  error line, `exit` fix confirmed live (cost $0.0046). 40 tests.

## 0.6.1 — wrapper fix, rebuilt engine
* **Fix:** a Bash command containing `exit` (e.g. `make || exit 1`) ended the wrapper's shell before the output was
  printed: the model saw no output and the temp file was left behind. An EXIT trap now prints it (exit code kept,
  `cd`/`export` unchanged). Regression test added; also fixed in `extras/variant_with_agent`. 38 tests.
* **Engine:** `engine_patch/` wheel rebuilt from `nutcracker-engine-src` (0.4.0 + outcome placeholders); all Rust
  tests pass; engine Python suite 157 passed after fixing a test that looked for `evals/` under `python/`.

## 0.6.0 — routing and cost guidance
* **New:** `/nutcracker:quick <request>` runs a routine request on Haiku (frontmatter `model:`); checked in a real
  session opened on Sonnet: the request ran only on Haiku. Haiku measured 8.9× cheaper with the same success on 27 tasks.
* **New:** measured cost playbook for regular messages (README): model routing, batching related requests into one
  session (−47…−49%), why turns are the multiplier, why context limits don't save money.
* **New:** `long` suite (`ab/tasks_long.py`): five jobs in one session.
* **Fix:** harness rejects `--total-budget-usd` below `--max-budget-usd` up front (before: every session was skipped).
* README rewritten as one document; this changelog added. 37 tests.

## 0.5.1 — agents and the engine, measured
* **Measured, not adopted:** Haiku investigator subagent with an explicit delegation instruction: 0 delegations in
  9 Sonnet sessions, +10.9% cost. Kept as `extras/variant_with_agent`.
* **New:** `ab/agentloop.py` — the engine in an agent loop you own (A Claude Code-like / B engine / C engine+gist),
  costs from usage at prices fitted exactly (0.00% error) to Claude Code's own cost reports.
* **Engine:** outcome placeholders (`outcome_chars`) in the Rust core, `engine_patch/`; Rust tests added.
* **Finding:** forcing an 8k context budget raised cost 83–90% (2.3× turns); the engine is a capacity tool.
* **Harness:** multi-arm runs (`--arm C=…`), pairwise reports (`report.py --pair A,C`), merged reports.

## 0.5.0 — stop summarizing what the model asked to read
* Never summarize file displays (`cat`, `sed -n`, `diff`, `git show`…) or code-like output below 30 KB.
* Default threshold 1,500 → 4,000 tokens.
* Investigator subagent no longer loaded by default (0 calls in 148 sessions).
* **Result:** Sonnet −6.0% (CI −10.7…−1.7%), 27/27 vs 27/27 — first pre-registered pass.

## 0.4.0 — rerun deltas, harder tests
* Same command again → change report vs the previous run; lines after a unique error kept (tracebacks).
* Haiku investigator subagent (`nutcracker:investigator`).
* Hard suite (lint loop, multi-failure, 3-service incident, marathon); pre-registration files.
* **Fix:** expected answers moved out of the agent's directory (a model could have read them; none did).
* **Fix:** `.cmds.json` sidecar matched the session-file pattern, so refs stopped resolving.
* **Fix:** budget guard skipped sessions instead of waiting for in-flight ones; spend counter carried across runs.
* Subagent-aware stream parsing; per-model cost; total budget guard.

## 0.3.0 — act before Claude Code's own preview
* `PreToolUse` Bash wrapper: Claude Code's 2 KB persisted-output preview overrode `PostToolUse` replacement, so
  v0.2 had zero effect. Same shell, exit code kept, never sets a permission decision (checked: denied stays denied).
* **Fix:** gist output lacked a trailing newline, gluing it to the next line.

## 0.2.0 — real A/B harness
* `ab/run_ab.py`: real `claude -p` sessions, stream-json usage, deterministic checkers, contamination checks,
  bootstrap CIs, a verdict rule fixed in advance. Offline fake CLI for tests.
* Gist v2: severity-ranked, grouped line shapes, JSON summaries (v1 missed a 500 error behind 960 warnings).
* **Fix:** relative `--claude` path broke after `cd`; a missing binary crashed the run; `stdin` warning.

## 0.1.0 — first plugin
* `PostToolUse` hook storing large output in Nutcracker and replacing it with a gist; stdio MCP server
  (restore / grep / search). **Fix:** a repeated `tool_use_id` made the engine refuse the entry.
