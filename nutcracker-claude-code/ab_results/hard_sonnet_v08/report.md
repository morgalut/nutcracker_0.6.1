# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 5 reps × 4 tasks, plugin `0.8.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 3 valid pairs < 10

Valid pairs: 3 · runs: 40 · invalid runs: 34

## Task success

A 3/3 · B 3/3 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.2093 | 0.1720 | -17.8% | -0.0124 | [-0.0310, 0.0029] | [-44.4%, +4.2%] |
| input tokens (incl. cache read/write) | 309,809 | 241,523 | -22.0% | -22,762 | [-45,637, 1,320] | [-44.2%, +1.3%] |
| cache-read tokens | 269,490 | 208,573 | -22.6% | -20,306 | [-39,061, 781] | [-43.5%, +0.9%] |
| output tokens | 2,109 | 1,943 | -7.9% | -55.3333 | [-156, 68.0000] | [-22.2%, +9.7%] |
| peak context per call | 72,175 | 64,810 | -10.2% | -2,455 | [-6,574, 539] | [-27.3%, +2.2%] |
| turns | 14 | 12 | -14.3% | -0.6667 | [-1.0000, 0.0000] | [-21.4%, +0.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| incident_3svc | 1 | 1 | 1 | -39.1% | -37.2% | 5→4 | 0/0 | 0 | 0 (0) | 0 |
| lint_loop | 1 | 1 | 1 | -13.1% | -23.0% | 5→4 | 0/0 | 0 | 1 (0) | 45,789 |
| multi_failure | 1 | 1 | 1 | +4.9% | +1.6% | 4→4 | 0/0 | 0 | 0 (0) | 0 |

## Invalid runs (excluded)

- marathon rep 0 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 0 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 1 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 1 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 1 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 1 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 1 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 1 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 1 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 1 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 2 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 2 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 2 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 2 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 2 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 2 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 2 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 2 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 3 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 3 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 3 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 3 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 3 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 3 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 3 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 3 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 4 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- lint_loop rep 4 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 4 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- multi_failure rep 4 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 4 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- incident_3svc rep 4 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 4 arm B: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)
- marathon rep 4 arm A: Claude Code error: You've hit your 5-hour limit · resets 11:40pm (Asia/Jerusalem)

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
