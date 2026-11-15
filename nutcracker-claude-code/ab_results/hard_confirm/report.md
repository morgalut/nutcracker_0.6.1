# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 5 reps × 4 tasks, plugin `0.4.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 20 · runs: 40 · invalid runs: 0

## Task success

A 20/20 · B 20/20 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.9515 | 0.9433 | -0.9% | -0.0004 | [-0.0052, 0.0038] | [-11.0%, +8.0%] |
| input tokens (incl. cache read/write) | 2,235,726 | 2,348,669 | +5.1% | 5,647 | [-3,333, 14,979] | [-3.0%, +13.4%] |
| cache-read tokens | 2,014,654 | 2,139,541 | +6.2% | 6,244 | [-1,648, 14,648] | [-1.6%, +14.5%] |
| output tokens | 19,741 | 20,667 | +4.7% | 46.3000 | [-5.8000, 103] | [-0.6%, +10.4%] |
| peak context per call | 482,050 | 470,094 | -2.5% | -598 | [-2,239, 770] | [-9.3%, +3.2%] |
| turns | 101 | 107 | +5.9% | 0.3000 | [0.0500, 0.6000] | [+1.0%, +11.9%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| incident_3svc | 5 | 5 | 5 | -12.8% | -3.3% | 24→25 | 0/0 | 0 | 2 (0) | 8,340 |
| lint_loop | 5 | 5 | 5 | +0.4% | +3.9% | 26→27 | 0/0 | 0 | 5 (0) | 221,676 |
| marathon | 5 | 5 | 5 | +6.5% | +14.7% | 31→35 | 0/0 | 0 | 2 (0) | 14,653 |
| multi_failure | 5 | 5 | 5 | +0.1% | +0.9% | 20→20 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
