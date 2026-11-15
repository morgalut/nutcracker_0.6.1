# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 9 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 27 · runs: 54 · invalid runs: 0

## Task success

A 27/27 · B 27/27 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1127 | 0.1158 | +2.8% | 0.0001 | [-0.0002, 0.0005] | [-5.9%, +11.5%] |
| input tokens (incl. cache read/write) | 3,756,018 | 3,766,690 | +0.3% | 395 | [-10,127, 10,750] | [-7.3%, +7.7%] |
| cache-read tokens | 3,358,408 | 3,335,270 | -0.7% | -857 | [-10,227, 8,655] | [-8.2%, +7.0%] |
| output tokens | 58,750 | 56,960 | -3.0% | -66.2963 | [-274, 196] | [-12.6%, +9.0%] |
| peak context per call | 749,903 | 783,729 | +4.5% | 1,253 | [-679, 3,408] | [-2.4%, +12.3%] |
| turns | 175 | 161 | -8.0% | -0.5185 | [-0.9259, -0.1481] | [-14.3%, -2.3%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| api_filter | 3 | 3 | 3 | -12.6% | -1.4% | 12→12 | 0/0 | 0 | 0 (0) | 0 |
| build_warning | 3 | 3 | 3 | -10.4% | -13.2% | 19→18 | 0/0 | 0 | 2 (0) | 320,146 |
| config_needle | 3 | 3 | 3 | +18.2% | +0.7% | 16→13 | 0/0 | 0 | 1 (0) | 190,185 |
| failing_test | 3 | 3 | 3 | -6.3% | -7.4% | 16→15 | 0/0 | 0 | 0 (0) | 0 |
| incident_3svc | 3 | 3 | 3 | -5.7% | -11.2% | 20→18 | 0/0 | 0 | 0 (0) | 0 |
| lint_loop | 3 | 3 | 3 | -0.7% | -1.7% | 21→21 | 0/0 | 0 | 3 (0) | 137,726 |
| log_incident | 3 | 3 | 3 | +28.5% | +7.5% | 15→13 | 0/0 | 0 | 1 (0) | 961,201 |
| marathon | 3 | 3 | 3 | +10.6% | +16.0% | 33→31 | 0/0 | 0 | 0 (0) | 0 |
| multi_failure | 3 | 3 | 3 | -0.7% | +0.3% | 23→20 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
