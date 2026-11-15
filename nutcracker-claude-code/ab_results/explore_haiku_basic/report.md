# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 2 reps × 5 tasks, plugin `0.4.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 1 valid pairs < 10

Valid pairs: 1 · runs: 3 · invalid runs: 0

## Task success

A 1/1 · B 1/1 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0024 | 0.0024 | +3.3% | 0.0001 | [nan, nan] | [+nan%, +nan%] |
| input tokens (incl. cache read/write) | 85,952 | 87,053 | +1.3% | 1,101 | [nan, nan] | [+nan%, +nan%] |
| cache-read tokens | 75,751 | 76,546 | +1.0% | 795 | [nan, nan] | [+nan%, +nan%] |
| output tokens | 655 | 719 | +9.8% | 64.0000 | [nan, nan] | [+nan%, +nan%] |
| peak context per call | 23,252 | 23,558 | +1.3% | 306 | [nan, nan] | [+nan%, +nan%] |
| turns | 5 | 5 | +0.0% | 0.0000 | [nan, nan] | [+nan%, +nan%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| failing_test | 1 | 1 | 1 | +3.3% | +1.3% | 5→5 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
