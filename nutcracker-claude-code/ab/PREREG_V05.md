# v0.5 final A/B: plan fixed before any v0.5 data (2026-11-14)

**History, stated up front.** v0.3 (basic suite, Sonnet), v0.4 (hard suite, Sonnet) and v0.4 (both suites, Haiku)
were each INCONCLUSIVE with no cost saving. v0.5's changes were chosen by looking at those runs:
(1) never summarize file displays (`cat`, `sed -n`, `diff`, ...) or code-like output below Claude Code's
own 30 KB persistence limit, (2) default threshold 1,500 → 4,000 tokens, (3) the investigator subagent is no
longer loaded by default (0 calls in 148 sessions). Because the changes were informed by earlier data, this test
uses new seeds (`--first-rep 50`) and is the last attempt reported. It is the third confirmatory test, so a single
PASS here carries less weight than a first-try PASS would.

**Design.** Both suites (9 tasks), 3 reps each = 27 pairs per model, two models analysed separately:
`sonnet` and `haiku`. Same settings as before, except per-session cap `--max-budget-usd 0.5` (the largest session
so far cost $0.08). Total spend for this test ≤ $3.60.

**Verdict.** Per model, all 27 pairs merged: the unchanged rule in `ab/report.py` (cost CI entirely below 0 and at
most one net loss on success = PASS). No reps added afterwards.
