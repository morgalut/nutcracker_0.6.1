# Quality A/B: `quality_haiku_t40`

Model haiku, max turns 40, 2.1.325 (Claude Code), plugin 0.7.0. Rule: `ab/PREREG_QUALITY.md`.

**Verdict: NO DIFFERENCE SHOWN** — success A 12/12, B 12/12; only B solved 0, only A solved 0; exact McNemar p = 1.0

| task | pairs | success A | success B | only B | only A | p | verdict | turns A → B | cost A → B | B sessions with a gist |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 12 | 12 | 12 | 0 | 0 | 1.0 | NO DIFFERENCE SHOWN | 6.08333 → 6.41667 | $0.00562 → $0.00634 | 9 |
| quality_build_root | 4 | 4 | 4 | 0 | 0 | 1.0 | NO DIFFERENCE SHOWN | 5.5 → 7.0 | $0.00515 → $0.00614 | 3 |
| quality_regression | 4 | 4 | 4 | 0 | 0 | 1.0 | NO DIFFERENCE SHOWN | 7.0 → 7.75 | $0.0057 → $0.00602 | 3 |
| quality_root_cause | 4 | 4 | 4 | 0 | 0 | 1.0 | NO DIFFERENCE SHOWN | 5.75 → 4.5 | $0.006 → $0.00687 | 3 |

Cost verdict (`ab/report.py`, descriptive here): INCONCLUSIVE
