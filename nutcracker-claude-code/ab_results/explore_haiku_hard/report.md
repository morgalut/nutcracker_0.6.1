# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 2 reps × 4 tasks, plugin `0.4.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 1 valid pairs < 10

Valid pairs: 1 · runs: 3 · invalid runs: 0

## Task success

A 1/1 · B 1/1 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0096 | 0.0057 | -40.1% | -0.0039 | [nan, nan] | [+nan%, +nan%] |
| input tokens (incl. cache read/write) | 286,393 | 174,916 | -38.9% | -111,477 | [nan, nan] | [+nan%, +nan%] |
| cache-read tokens | 260,039 | 158,492 | -39.1% | -101,547 | [nan, nan] | [+nan%, +nan%] |
| output tokens | 7,416 | 4,223 | -43.1% | -3,193 | [nan, nan] | [+nan%, +nan%] |
| peak context per call | 39,395 | 29,469 | -25.2% | -9,926 | [nan, nan] | [+nan%, +nan%] |
| turns | 9 | 7 | -22.2% | -2.0000 | [nan, nan] | [+nan%, +nan%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| lint_loop | 1 | 1 | 1 | -40.1% | -38.9% | 9→7 | 0/0 | 0 | 1 (0) | 46,062 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
