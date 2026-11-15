# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 1 tasks, plugin `0.5.1`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 3 valid pairs < 10

Valid pairs: 3 · runs: 6 · invalid runs: 0

## Task success

A 3/3 · B 3/3 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.2200 | 0.2115 | -3.9% | -0.0028 | [-0.0111, 0.0014] | [-15.1%, +2.0%] |
| input tokens (incl. cache read/write) | 578,655 | 530,165 | -8.4% | -16,163 | [-156,293, 105,991] | [-81.0%, +55.0%] |
| cache-read tokens | 535,670 | 487,030 | -9.1% | -16,213 | [-158,627, 108,377] | [-88.8%, +60.7%] |
| output tokens | 5,903 | 5,501 | -6.8% | -134 | [-343, 50.0000] | [-17.4%, +2.5%] |
| peak context per call | 82,114 | 82,268 | +0.2% | 51.3333 | [-2,396, 2,348] | [-8.8%, +8.6%] |
| turns | 40 | 37 | -7.5% | -1.0000 | [-3.0000, 1.0000] | [-22.5%, +7.5%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| long_haul | 3 | 3 | 3 | -3.9% | -8.4% | 40→37 | 0/0 | 0 | 2 (0) | 379,839 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
