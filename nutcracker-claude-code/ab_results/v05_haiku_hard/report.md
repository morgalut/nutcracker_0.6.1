# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 4 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 12 · runs: 24 · invalid runs: 0

## Task success

A 12/12 · B 12/12 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0726 | 0.0742 | +2.3% | 0.0001 | [-0.0005, 0.0008] | [-9.0%, +13.2%] |
| input tokens (incl. cache read/write) | 2,233,870 | 2,288,364 | +2.4% | 4,541 | [-16,347, 23,879] | [-8.8%, +12.8%] |
| cache-read tokens | 1,985,138 | 2,035,359 | +2.5% | 4,185 | [-14,753, 21,875] | [-8.9%, +13.2%] |
| output tokens | 43,304 | 44,527 | +2.8% | 102 | [-345, 644] | [-9.5%, +17.9%] |
| peak context per call | 405,282 | 409,557 | +1.1% | 356 | [-2,803, 4,159] | [-8.3%, +12.3%] |
| turns | 97 | 90 | -7.2% | -0.5833 | [-1.4167, 0.0833] | [-17.5%, +1.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| incident_3svc | 3 | 3 | 3 | -5.7% | -11.2% | 20→18 | 0/0 | 0 | 0 (0) | 0 |
| lint_loop | 3 | 3 | 3 | -0.7% | -1.7% | 21→21 | 0/0 | 0 | 3 (0) | 137,726 |
| marathon | 3 | 3 | 3 | +10.6% | +16.0% | 33→31 | 0/0 | 0 | 0 (0) | 0 |
| multi_failure | 3 | 3 | 3 | -0.7% | +0.3% | 23→20 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
