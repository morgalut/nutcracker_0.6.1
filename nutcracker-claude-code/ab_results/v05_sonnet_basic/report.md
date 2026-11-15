# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 5 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 15 · runs: 30 · invalid runs: 0

## Task success

A 15/15 · B 15/15 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.4330 | 0.4100 | -5.3% | -0.0015 | [-0.0041, 0.0004] | [-14.2%, +1.5%] |
| input tokens (incl. cache read/write) | 1,196,331 | 1,083,975 | -9.4% | -7,490 | [-16,785, 249] | [-21.0%, +0.3%] |
| cache-read tokens | 1,089,811 | 981,702 | -9.9% | -7,207 | [-16,072, 213] | [-22.1%, +0.3%] |
| output tokens | 5,774 | 5,618 | -2.7% | -10.4000 | [-56.5333, 29.8667] | [-14.7%, +7.8%] |
| peak context per call | 302,283 | 298,046 | -1.4% | -282 | [-811, 111] | [-4.0%, +0.5%] |
| turns | 61 | 56 | -8.2% | -0.3333 | [-0.7333, 0.0000] | [-18.0%, +0.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| api_filter | 3 | 3 | 3 | +2.8% | +0.4% | 9→9 | 0/0 | 0 | 0 (0) | 0 |
| build_warning | 3 | 3 | 3 | -23.3% | -29.5% | 16→12 | 0/0 | 0 | 1 (0) | 160,914 |
| config_needle | 3 | 3 | 3 | +0.1% | -0.1% | 12→12 | 0/0 | 0 | 3 (0) | 570,433 |
| failing_test | 3 | 3 | 3 | +0.6% | +0.2% | 12→12 | 0/0 | 0 | 0 (0) | 0 |
| log_incident | 3 | 3 | 3 | -0.1% | -7.3% | 12→11 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
