# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 1 reps × 4 tasks, plugin `0.4.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 4 valid pairs < 10

Valid pairs: 4 · runs: 8 · invalid runs: 0

## Task success

A 4/4 · B 4/4 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1911 | 0.1865 | -2.4% | -0.0012 | [-0.0052, 0.0049] | [-10.8%, +10.2%] |
| input tokens (incl. cache read/write) | 444,016 | 441,834 | -0.5% | -546 | [-13,673, 9,942] | [-12.3%, +9.0%] |
| cache-read tokens | 398,660 | 400,678 | +0.5% | 504 | [-13,310, 11,444] | [-13.4%, +11.5%] |
| output tokens | 3,789 | 4,355 | +14.9% | 142 | [-86.7500, 513] | [-9.2%, +54.2%] |
| peak context per call | 97,552 | 93,352 | -4.3% | -1,050 | [-4,389, 1,836] | [-18.0%, +7.5%] |
| turns | 20 | 20 | +0.0% | 0.0000 | [-0.7500, 0.7500] | [-15.0%, +15.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| incident_3svc | 1 | 1 | 1 | +22.3% | +11.2% | 5→5 | 0/0 | 0 | 0 (0) | 0 |
| lint_loop | 1 | 1 | 1 | -11.0% | -20.9% | 5→4 | 0/0 | 0 | 1 (0) | 45,439 |
| marathon | 1 | 1 | 1 | -7.6% | +5.4% | 6→7 | 0/0 | 0 | 0 (0) | 0 |
| multi_failure | 1 | 1 | 1 | -6.1% | -1.2% | 4→4 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
