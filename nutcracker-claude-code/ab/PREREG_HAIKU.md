# Haiku A/B: plan fixed before the confirmatory Haiku data (2026-11-14, plugin 0.4.0)

**Why a second test.** The Sonnet confirmatory test (`PREREG.md`) found no effect: Sonnet keeps large output out
of its context on its own (`| tail`, `grep`, scripts), so the plugin rarely acts. An exploratory Haiku pilot
(6 sessions, `ab_results/explore_haiku_*`, excluded here) suggested Haiku pulls large output in (lint_loop:
286k vs 175k input tokens). This test checks that on new seeds with enough pairs.

**Arms and settings.** As in `PREREG.md`, except: model `haiku`, `--max-budget-usd 0.5` per session,
`--total-budget-usd 2.0` for the whole test.

**Tasks.** All 9 tasks: basic suite (5) and hard suite (4), unchanged.

**Size.** 6 reps per task (`--first-rep 30`, new seeds) = 54 pairs, 108 sessions. Fixed now; no reps added later.

**Verdict.** The same rule (`ab/report.py`), applied to all 54 pairs together (both suites' results merged):
PASS needs a 95% bootstrap CI of the paired cost difference entirely below 0 and at most one net loss on success.
Per-suite and per-task numbers are descriptive.
