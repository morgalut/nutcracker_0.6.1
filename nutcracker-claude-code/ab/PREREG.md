# Hard-suite A/B: plan fixed before any hard-suite data (2026-11-14, plugin 0.4.0)

**Question.** Does the Nutcracker plugin (gist/delta wrapper + MCP restore/grep + `nutcracker:investigator`
Haiku subagent) lower the provider-reported cost of real Claude Code sessions on long, output-heavy tasks,
without lowering task success?

**Arms.** A = Claude Code without the plugin. B = the same with `--plugin-dir`. Both: model `sonnet`,
`--setting-sources project,local`, the same `--allowedTools` (incl. `Task`, so A may use built-in subagents),
`--max-turns 60`, `--max-budget-usd 1.5` per session, fresh fixture per session, A/B order alternated.

**Tasks.** `ab/tasks_hard.py`: lint_loop, multi_failure, incident_3svc, marathon (unchanged after this point).
Checkers run against files left behind; expected answers never live in the agent's directory.

**Stage 1, pilot (exploratory, excluded from the verdict).** 1 rep (`--first-rep 0`), 8 sessions. Used only to
estimate cost and catch harness problems. Plugin bugs found here may be fixed; tasks and rules may not change.

**Stage 2, confirmatory.** Reps start at `--first-rep 1` (new seeds). Number of reps fixed from the pilot:
N = min(5, floor(0.9 × remaining budget / pilot cost)), at least 2. Total spend for both stages ≤ $7.50
(`--total-budget-usd`), keeping a margin under the $10 credit.

**Primary metric.** Cost (USD, `total_cost_usd`). **Verdict** (unchanged, `ab/report.py`): PASS needs ≥10 valid
pairs (with 4 tasks: N ≥ 3), a 95% bootstrap CI of the paired cost difference entirely below 0, and at most one net
loss on task success. Otherwise FAIL or INCONCLUSIVE. No reps are added after looking at Stage 2 results.

**Secondary (descriptive).** Input tokens, cache-read tokens, turns, peak context, per-task changes, subagent use,
restore/grep calls, delta reports.
