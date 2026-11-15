# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 6 reps × 4 tasks, plugin `0.4.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 24 · runs: 48 · invalid runs: 0

## Task success

A 24/24 · B 24/24 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1446 | 0.1561 | +8.0% | 0.0005 | [-0.0005, 0.0014] | [-8.2%, +23.4%] |
| input tokens (incl. cache read/write) | 4,250,083 | 4,822,702 | +13.5% | 23,859 | [-7,394, 57,034] | [-4.2%, +32.2%] |
| cache-read tokens | 3,760,444 | 4,375,223 | +16.3% | 25,616 | [-3,192, 56,931] | [-2.0%, +36.3%] |
| output tokens | 91,624 | 112,869 | +23.2% | 885 | [-24.5833, 1,803] | [-0.6%, +47.2%] |
| peak context per call | 802,759 | 760,545 | -5.3% | -1,759 | [-5,469, 859] | [-16.4%, +2.6%] |
| turns | 185 | 227 | +22.7% | 1.7500 | [0.5417, 3.1250] | [+7.0%, +40.5%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| incident_3svc | 6 | 6 | 6 | -30.7% | -25.7% | 36→32 | 0/0 | 0 | 7 (0) | 40,022 |
| lint_loop | 6 | 6 | 6 | +17.7% | +13.3% | 41→49 | 0/0 | 0 | 7 (0) | 286,458 |
| marathon | 6 | 6 | 6 | +19.9% | +35.0% | 63→94 | 0/0 | 0 | 14 (0) | 81,480 |
| multi_failure | 6 | 6 | 6 | +9.8% | +17.9% | 45→52 | 0/0 | 0 | 3 (0) | 28,047 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
