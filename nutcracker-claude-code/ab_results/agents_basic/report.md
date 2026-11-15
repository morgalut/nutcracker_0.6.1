# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 1 reps × 5 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 5 valid pairs < 10

Valid pairs: 5 · runs: 15 · invalid runs: 0

## Task success

A 5/5 · B 5/5 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1353 | 0.1368 | +1.1% | 0.0003 | [0.0001, 0.0005] | [+0.3%, +1.9%] |
| input tokens (incl. cache read/write) | 367,237 | 368,185 | +0.3% | 190 | [69.4000, 303] | [+0.1%, +0.4%] |
| cache-read tokens | 333,069 | 333,913 | +0.3% | 169 | [63.8000, 247] | [+0.1%, +0.4%] |
| output tokens | 1,660 | 1,778 | +7.1% | 23.6000 | [7.2000, 44.8000] | [+2.2%, +13.5%] |
| peak context per call | 99,425 | 99,529 | +0.1% | 20.8000 | [-68.8000, 91.6000] | [-0.3%, +0.5%] |
| turns | 19 | 19 | +0.0% | 0.0000 | [0.0000, 0.0000] | [+0.0%, +0.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| api_filter | 1 | 1 | 1 | +1.8% | +0.4% | 3→3 | 0/0 | 0 | 0 (0) | 0 |
| build_warning | 1 | 1 | 1 | +1.3% | +0.5% | 4→4 | 0/0 | 0 | 0 (0) | 0 |
| config_needle | 1 | 1 | 1 | +2.1% | -0.1% | 4→4 | 0/0 | 0 | 1 (0) | 190,372 |
| failing_test | 1 | 1 | 1 | -0.3% | +0.1% | 4→4 | 0/0 | 0 | 0 (0) | 0 |
| log_incident | 1 | 1 | 1 | +0.7% | +0.4% | 4→4 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
