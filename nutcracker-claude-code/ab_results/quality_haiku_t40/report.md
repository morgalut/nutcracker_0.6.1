# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 4 reps × 3 tasks, plugin `0.7.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 12 · runs: 24 · invalid runs: 0

## Task success

A 12/12 · B 12/12 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0674 | 0.0761 | +12.9% | 0.0007 | [-0.0003, 0.0020] | [-6.0%, +35.9%] |
| input tokens (incl. cache read/write) | 1,722,839 | 1,907,595 | +10.7% | 15,396 | [-11,473, 42,987] | [-8.0%, +29.9%] |
| cache-read tokens | 1,520,748 | 1,667,368 | +9.6% | 12,218 | [-12,061, 37,678] | [-9.5%, +29.7%] |
| output tokens | 23,644 | 22,803 | -3.6% | -70.0833 | [-442, 324] | [-22.5%, +16.4%] |
| peak context per call | 329,481 | 367,615 | +11.6% | 3,178 | [-727, 8,936] | [-2.6%, +32.5%] |
| turns | 73 | 77 | +5.5% | 0.3333 | [-0.6667, 1.4167] | [-11.0%, +23.3%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| quality_build_root | 4 | 4 | 4 | +19.1% | +27.8% | 22→28 | 0/0 | 1 | 3 (0) | 284,566 |
| quality_regression | 4 | 4 | 4 | +5.5% | +10.6% | 28→31 | 0/0 | 0 | 3 (0) | 1,144,973 |
| quality_root_cause | 4 | 4 | 4 | +14.5% | -4.6% | 23→18 | 0/0 | 0 | 3 (0) | 2,924,628 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
