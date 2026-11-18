# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 8 reps × 3 tasks, plugin `0.7.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **FAIL** — cost CI entirely above 0 (the plugin costs more)

Valid pairs: 24 · runs: 48 · invalid runs: 0

## Task success

A 5/24 · B 11/24 · pairs only A solved: 1 · only B solved: 7

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1016 | 0.1111 | +9.3% | 0.0004 | [0.0000, 0.0009] | [+0.6%, +20.2%] |
| input tokens (incl. cache read/write) | 2,099,807 | 2,256,600 | +7.5% | 6,533 | [2,322, 12,063] | [+2.7%, +13.8%] |
| cache-read tokens | 1,757,092 | 1,870,646 | +6.5% | 4,731 | [2,013, 8,223] | [+2.7%, +11.2%] |
| output tokens | 31,022 | 30,408 | -2.0% | -25.5833 | [-142, 89.3750] | [-11.0%, +6.9%] |
| peak context per call | 597,595 | 640,834 | +7.2% | 1,802 | [130, 3,926] | [+0.5%, +15.8%] |
| turns | 119 | 112 | -5.9% | -0.2917 | [-0.4583, -0.1250] | [-9.2%, -2.5%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| quality_build_root | 8 | 3 | 3 | +10.0% | +4.7% | 39→39 | 0/0 | 3 | 3 (0) | 289,380 |
| quality_regression | 8 | 0 | 0 | +1.3% | +0.1% | 40→40 | 0/0 | 0 | 5 (0) | 1,902,662 |
| quality_root_cause | 8 | 2 | 8 | +15.8% | +17.3% | 40→33 | 0/0 | 0 | 6 (0) | 8,720,828 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
