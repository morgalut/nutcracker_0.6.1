# Pre-registration: does the plugin make Claude *more correct*? (written 2026-11-18, before any plugin-arm data)

## Why
Every earlier A/B (472 sessions) had success ≈ 100% in both arms, so it could only measure cost. This run asks the
quality question: with plugin 0.7.0, does Claude reach the right answer more often?

## Suite `quality` (`ab/tasks_quality.py`, fixed before this run)
* `quality_root_cause`: 1.4 MB service log; HTTP 500s start after one quiet root-cause error; loud decoys
  (a repeated downstream error, a recurring db-pool error, 7 unrelated one-off errors, a deploy line).
* `quality_build_root`: 100 KB build log; two-level failure cascade, the loud module (36 victims) is itself a victim.
* `quality_regression` (**control**): 370 KB latency CSV, no error words; the always-slow endpoint is the decoy.
Answers are written to a file and checked by script. Output ships as a gzip blob so the answer is never in source.

## Calibration (arm A only, never saw the plugin; Haiku, Claude Code 2.1.325)
| run | max turns | baseline success |
|---|---|---|
| `quality_pilot0_leaky_haiku` (first draft, answer readable in the generator — discarded) | 40 | 9/9 |
| `quality_pilot_haiku` | 40 | 12/12 |
| `quality_pilot_haiku_t6` | 6 | 11/12 |
| `quality_pilot_haiku_t5` | 5 | 8/12 (control 0/4, others 8/8) |
| `quality_pilot_haiku_t4` | 4 | 1/9 |
| `quality_pilot_haiku_t3` | 3 | 0/9 |

Reading: **with enough steps Claude is already correct** (ceiling). A difference can only show when steps are
scarce, so the turn limit is the stress variable. A win under a turn limit means "right answer in fewer steps",
not "smarter"; it will be reported in those words.

## Design
Arms **A** no plugin, **B** plugin 0.7.0 (this branch). Model `haiku`. Same task + seed per pair, order rotated by the
harness. Fresh seeds, never used before.
1. **Primary**: `--max-turns 4`, reps 120–127 → 24 pairs. Out: `ab_results/quality_haiku_t4`.
2. Secondary: `--max-turns 5`, reps 120–127 → 24 pairs. Out: `ab_results/quality_haiku_t5`.
3. Secondary (no harm): `--max-turns 40`, reps 130–133 → 12 pairs. Out: `ab_results/quality_haiku_t40`.
Caps: $0.30 per session, $3.00 in total.

## Analysis (`ab/quality.py`, written before data)
Paired success. b = pairs only B solved, c = pairs only A solved. Exact two-sided McNemar (binomial on b + c, p = ½).
* **BETTER**: b > c and p < 0.05.  **WORSE**: c > b and p < 0.05.  Otherwise **NO DIFFERENCE SHOWN**.
* Reported per task as well; the control task is expected to show no gain. If the gain comes only from the control,
  that is reported as such.
* Cost and turns are reported descriptively (the cost verdict of `ab/report.py` is also printed).

## What would count against the plugin
* WORSE in any of the three runs.
* NO DIFFERENCE SHOWN in the primary: the gist does not help Claude reach a correct answer even when steps are scarce.
