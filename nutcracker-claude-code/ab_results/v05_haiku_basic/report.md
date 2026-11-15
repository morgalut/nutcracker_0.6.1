# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 5 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 15 · runs: 30 · invalid runs: 0

## Task success

A 15/15 · B 15/15 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0401 | 0.0415 | +3.6% | 0.0001 | [-0.0002, 0.0005] | [-8.9%, +18.2%] |
| input tokens (incl. cache read/write) | 1,522,148 | 1,478,326 | -2.9% | -2,921 | [-11,917, 7,083] | [-11.7%, +7.0%] |
| cache-read tokens | 1,373,270 | 1,299,911 | -5.3% | -4,891 | [-12,678, 3,677] | [-13.8%, +4.0%] |
| output tokens | 15,446 | 12,433 | -19.5% | -201 | [-329, -86.4667] | [-31.9%, -8.4%] |
| peak context per call | 344,621 | 374,172 | +8.6% | 1,970 | [0.1333, 4,357] | [+0.0%, +19.0%] |
| turns | 78 | 71 | -9.0% | -0.4667 | [-0.8000, -0.0667] | [-15.4%, -1.3%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| api_filter | 3 | 3 | 3 | -12.6% | -1.4% | 12→12 | 0/0 | 0 | 0 (0) | 0 |
| build_warning | 3 | 3 | 3 | -10.4% | -13.2% | 19→18 | 0/0 | 0 | 2 (0) | 320,146 |
| config_needle | 3 | 3 | 3 | +18.2% | +0.7% | 16→13 | 0/0 | 0 | 1 (0) | 190,185 |
| failing_test | 3 | 3 | 3 | -6.3% | -7.4% | 16→15 | 0/0 | 0 | 0 (0) | 0 |
| log_incident | 3 | 3 | 3 | +28.5% | +7.5% | 15→13 | 0/0 | 0 | 1 (0) | 961,201 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
