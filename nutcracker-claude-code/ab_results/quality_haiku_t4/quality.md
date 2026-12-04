# Quality A/B: `quality_haiku_t4`

Model haiku, max turns 4, 2.1.325 (Claude Code), plugin 0.7.0. Rule: `ab/PREREG_QUALITY.md`.

**Verdict: NO DIFFERENCE SHOWN** — success A 5/24, B 11/24; only B solved 7, only A solved 1; exact McNemar p = 0.0703

| task | pairs | success A | success B | only B | only A | p | verdict | turns A → B | cost A → B | B sessions with a gist |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 24 | 5 | 11 | 7 | 1 | 0.0703 | NO DIFFERENCE SHOWN | 4.95833 → 4.66667 | $0.00423 → $0.00463 | 14 |
| quality_build_root | 8 | 3 | 3 | 1 | 1 | 1.0 | NO DIFFERENCE SHOWN | 4.875 → 4.875 | $0.00433 → $0.00477 | 3 |
| quality_regression | 8 | 0 | 0 | 0 | 0 | 1.0 | NO DIFFERENCE SHOWN | 5.0 → 5.0 | $0.00393 → $0.00398 | 5 |
| quality_root_cause | 8 | 2 | 8 | 6 | 0 | 0.0312 | BETTER | 5.0 → 4.125 | $0.00444 → $0.00514 | 6 |

Cost verdict (`ab/report.py`, descriptive here): FAIL
