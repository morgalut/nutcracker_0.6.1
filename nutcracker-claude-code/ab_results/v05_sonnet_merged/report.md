# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 9 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **PASS** — cost CI entirely below 0 and success non-inferior

Valid pairs: 27 · runs: 54 · invalid runs: 0

## Task success

A 27/27 · B 27/27 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 1.0034 | 0.9435 | -6.0% | -0.0022 | [-0.0040, -0.0006] | [-10.7%, -1.7%] |
| input tokens (incl. cache read/write) | 2,585,764 | 2,395,216 | -7.4% | -7,057 | [-13,240, -1,768] | [-13.8%, -1.8%] |
| cache-read tokens | 2,350,352 | 2,173,936 | -7.5% | -6,534 | [-12,380, -1,574] | [-14.2%, -1.8%] |
| output tokens | 17,991 | 17,301 | -3.8% | -25.5556 | [-66.7407, 16.2593] | [-10.0%, +2.4%] |
| peak context per call | 587,757 | 573,639 | -2.4% | -523 | [-962, -137] | [-4.4%, -0.6%] |
| turns | 124 | 117 | -5.6% | -0.2593 | [-0.5185, -0.0370] | [-11.3%, -0.8%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| api_filter | 3 | 3 | 3 | +2.8% | +0.4% | 9→9 | 0/0 | 0 | 0 (0) | 0 |
| build_warning | 3 | 3 | 3 | -23.3% | -29.5% | 16→12 | 0/0 | 0 | 1 (0) | 160,914 |
| config_needle | 3 | 3 | 3 | +0.1% | -0.1% | 12→12 | 0/0 | 0 | 3 (0) | 570,433 |
| failing_test | 3 | 3 | 3 | +0.6% | +0.2% | 12→12 | 0/0 | 0 | 0 (0) | 0 |
| incident_3svc | 3 | 3 | 3 | -9.7% | -7.7% | 16→16 | 0/0 | 0 | 1 (0) | 82,839 |
| lint_loop | 3 | 3 | 3 | -12.0% | -15.1% | 15→13 | 0/0 | 0 | 3 (0) | 131,851 |
| log_incident | 3 | 3 | 3 | -0.1% | -7.3% | 12→11 | 0/0 | 0 | 0 (0) | 0 |
| marathon | 3 | 3 | 3 | -1.6% | -0.1% | 20→20 | 0/0 | 0 | 0 (0) | 0 |
| multi_failure | 3 | 3 | 3 | -4.5% | -1.3% | 12→12 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
