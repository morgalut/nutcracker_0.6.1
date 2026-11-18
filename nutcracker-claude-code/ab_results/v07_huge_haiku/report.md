# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 5 reps × 2 tasks, plugin `0.6.1`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 10 · runs: 30 · invalid runs: 0

## Task success

A 10/10 · B 10/10 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0432 | 0.0507 | +17.4% | 0.0008 | [-0.0002, 0.0017] | [-5.7%, +39.9%] |
| input tokens (incl. cache read/write) | 1,049,259 | 1,179,119 | +12.4% | 12,986 | [-3,426, 28,332] | [-3.3%, +27.0%] |
| cache-read tokens | 906,319 | 1,002,050 | +10.6% | 9,573 | [-2,745, 21,179] | [-3.0%, +23.4%] |
| output tokens | 11,028 | 10,515 | -4.7% | -51.3000 | [-164, 44.1000] | [-14.9%, +4.0%] |
| peak context per call | 249,128 | 283,257 | +13.7% | 3,413 | [-1,081, 7,825] | [-4.3%, +31.4%] |
| turns | 49 | 48 | -2.0% | -0.1000 | [-0.7000, 0.4000] | [-14.3%, +8.2%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| huge_incident | 5 | 5 | 5 | +28.1% | +17.2% | 29→26 | 0/0 | 0 | 1 (0) | 18,852 |
| huge_inventory | 5 | 5 | 5 | +1.7% | +5.0% | 20→22 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
