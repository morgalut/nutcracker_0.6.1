# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 8 reps × 3 tasks, plugin `0.7.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 24 · runs: 48 · invalid runs: 0

## Task success

A 15/24 · B 18/24 · pairs only A solved: 1 · only B solved: 4

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1195 | 0.1172 | -1.9% | -0.0001 | [-0.0007, 0.0004] | [-14.5%, +7.8%] |
| input tokens (incl. cache read/write) | 2,740,012 | 2,696,727 | -1.6% | -1,804 | [-13,202, 7,352] | [-11.6%, +6.4%] |
| cache-read tokens | 2,358,290 | 2,311,434 | -2.0% | -1,952 | [-10,951, 5,406] | [-11.1%, +5.5%] |
| output tokens | 39,285 | 34,149 | -13.1% | -214 | [-376, -40.6250] | [-23.0%, -2.5%] |
| peak context per call | 636,558 | 640,137 | +0.6% | 149 | [-2,404, 2,166] | [-9.1%, +8.2%] |
| turns | 135 | 125 | -7.4% | -0.4167 | [-0.7083, -0.1250] | [-12.6%, -2.2%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| quality_build_root | 8 | 7 | 7 | +3.1% | +5.3% | 43→42 | 0/0 | 0 | 4 (0) | 377,703 |
| quality_regression | 8 | 0 | 3 | +3.8% | +2.2% | 48→47 | 0/0 | 0 | 7 (0) | 2,664,816 |
| quality_root_cause | 8 | 8 | 8 | -10.6% | -10.8% | 44→36 | 0/0 | 0 | 8 (0) | 8,771,359 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
