# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 6 reps × 5 tasks, plugin `0.4.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 30 · runs: 60 · invalid runs: 0

## Task success

A 30/30 · B 30/30 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0799 | 0.0779 | -2.5% | -0.0001 | [-0.0002, 0.0001] | [-8.6%, +2.4%] |
| input tokens (incl. cache read/write) | 2,956,876 | 2,882,979 | -2.5% | -2,463 | [-8,379, 2,772] | [-8.5%, +2.8%] |
| cache-read tokens | 2,647,399 | 2,574,657 | -2.7% | -2,425 | [-7,686, 2,396] | [-8.7%, +2.7%] |
| output tokens | 29,539 | 27,224 | -7.8% | -77.1667 | [-145, -4.4333] | [-14.8%, -0.5%] |
| peak context per call | 700,975 | 699,828 | -0.2% | -38.2333 | [-862, 583] | [-3.7%, +2.5%] |
| turns | 148 | 146 | -1.4% | -0.0667 | [-0.2667, 0.1333] | [-5.4%, +2.7%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| api_filter | 6 | 6 | 6 | -0.2% | +0.8% | 24→24 | 0/0 | 0 | 0 (0) | 0 |
| build_warning | 6 | 6 | 6 | +0.8% | -1.2% | 37→36 | 0/0 | 0 | 1 (0) | 160,193 |
| config_needle | 6 | 6 | 6 | -1.7% | +0.5% | 27→29 | 0/0 | 0 | 5 (0) | 605,555 |
| failing_test | 6 | 6 | 6 | -1.3% | +0.4% | 30→30 | 0/0 | 0 | 1 (0) | 186,401 |
| log_incident | 6 | 6 | 6 | -9.5% | -11.1% | 30→27 | 0/0 | 0 | 6 (0) | 93,688 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
