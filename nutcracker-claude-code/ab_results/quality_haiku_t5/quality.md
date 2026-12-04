# Quality A/B: `quality_haiku_t5`

Model haiku, max turns 5, 2.1.325 (Claude Code), plugin 0.7.0. Rule: `ab/PREREG_QUALITY.md`.

**Verdict: NO DIFFERENCE SHOWN** — success A 15/24, B 18/24; only B solved 4, only A solved 1; exact McNemar p = 0.375

| task | pairs | success A | success B | only B | only A | p | verdict | turns A → B | cost A → B | B sessions with a gist |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 24 | 15 | 18 | 4 | 1 | 0.375 | NO DIFFERENCE SHOWN | 5.625 → 5.20833 | $0.00498 → $0.00488 | 19 |
| quality_build_root | 8 | 7 | 7 | 1 | 1 | 1.0 | NO DIFFERENCE SHOWN | 5.375 → 5.25 | $0.00476 → $0.00491 | 4 |
| quality_regression | 8 | 0 | 3 | 3 | 0 | 0.25 | NO DIFFERENCE SHOWN | 6.0 → 5.875 | $0.00445 → $0.00462 | 7 |
| quality_root_cause | 8 | 8 | 8 | 0 | 0 | 1.0 | NO DIFFERENCE SHOWN | 5.5 → 4.5 | $0.00573 → $0.00512 | 8 |

Cost verdict (`ab/report.py`, descriptive here): INCONCLUSIVE
