# Pre-registration: plugin 0.7.0 on outputs over 1 MiB (written 2026-11-18, before any data)

## Why
A live session on 2026-11-15 showed that plugin ≤ 0.6.1 could not store any tool output over 1 MiB (the engine's
per-entry limit): the hook failed open, Claude Code showed its 2 KB preview, and the model got no `nc:` ref.
0.6.2 stores such output in parts. No earlier suite had output over 1 MiB (largest ≈ 0.6 MB), so earlier A/B
results say nothing about this regime.

## Design
* Suite `huge` (`ab/tasks_huge.py`, fixed before data): `huge_incident` (4.4 MB log, find the one HTTP 500 and its
  upstream) and `huge_inventory` (2.2 MB JSON, find the negative-stock SKU and count discontinued items).
  Answers are in the middle third. Success is checked by script against the files the agent leaves.
* Arms, same task and seed per triple, order alternated by the harness:
  **A** no plugin · **B** plugin 0.6.1 (zip, before the fix) · **C** plugin 0.7.0 (this branch).
* Model `haiku`, Claude Code 2.1.325, reps 5 with `--first-rep 70` (seeds never used before), so 10 pairs per
  comparison (= `MIN_PAIRS`). Caps: $0.30 per session, $1.50 total.

## Questions and verdicts (rule = `ab/report.py`, unchanged)
1. **Primary — does the fix matter? B vs C** (`--pair B,C`, C shown as B).
2. Secondary — plugin vs no plugin on huge output: A vs C (`--pair A,C`).
3. Descriptive only: did arm B/C get a gist (`shrunk_results`) and use restore/grep (`nutcracker_tool_calls`).

PASS = cost-change 95% CI entirely below 0 and success non-inferior (margin 1 pair). FAIL = CI entirely above 0
or success inferior. Anything else INCONCLUSIVE. With 10 pairs this run can detect only large effects;
an INCONCLUSIVE result will be reported as such, not reworded.

## What would count against 0.7.0
* C solves fewer tasks than A or B.
* C costs more than B with a CI above 0 (the gist made the model work harder than the 2 KB preview did).
