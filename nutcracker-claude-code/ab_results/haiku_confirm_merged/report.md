# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 6 reps × 9 tasks, plugin `0.4.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 54 · runs: 108 · invalid runs: 0

## Task success

A 54/54 · B 54/54 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.2245 | 0.2340 | +4.2% | 0.0002 | [-0.0003, 0.0006] | [-6.3%, +14.5%] |
| input tokens (incl. cache read/write) | 7,206,959 | 7,705,681 | +6.9% | 9,236 | [-5,155, 24,790] | [-3.9%, +18.6%] |
| cache-read tokens | 6,407,843 | 6,949,880 | +8.5% | 10,038 | [-3,114, 24,771] | [-2.6%, +20.9%] |
| output tokens | 121,163 | 140,093 | +15.6% | 351 | [-51.0185, 785] | [-2.3%, +35.0%] |
| peak context per call | 1,503,734 | 1,460,373 | -2.9% | -803 | [-2,538, 467] | [-9.1%, +1.7%] |
| turns | 333 | 373 | +12.0% | 0.7407 | [0.1481, 1.4074] | [+2.4%, +22.8%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| api_filter | 6 | 6 | 6 | -0.2% | +0.8% | 24→24 | 0/0 | 0 | 0 (0) | 0 |
| build_warning | 6 | 6 | 6 | +0.8% | -1.2% | 37→36 | 0/0 | 0 | 1 (0) | 160,193 |
| config_needle | 6 | 6 | 6 | -1.7% | +0.5% | 27→29 | 0/0 | 0 | 5 (0) | 605,555 |
| failing_test | 6 | 6 | 6 | -1.3% | +0.4% | 30→30 | 0/0 | 0 | 1 (0) | 186,401 |
| incident_3svc | 6 | 6 | 6 | -30.7% | -25.7% | 36→32 | 0/0 | 0 | 7 (0) | 40,022 |
| lint_loop | 6 | 6 | 6 | +17.7% | +13.3% | 41→49 | 0/0 | 0 | 7 (0) | 286,458 |
| log_incident | 6 | 6 | 6 | -9.5% | -11.1% | 30→27 | 0/0 | 0 | 6 (0) | 93,688 |
| marathon | 6 | 6 | 6 | +19.9% | +35.0% | 63→94 | 0/0 | 0 | 14 (0) | 81,480 |
| multi_failure | 6 | 6 | 6 | +9.8% | +17.9% | 45→52 | 0/0 | 0 | 3 (0) | 28,047 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
