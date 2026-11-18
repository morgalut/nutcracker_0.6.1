# Nutcracker plugin: A/B in real Claude Code sessions

**Comparison:** A (shown as A) vs C (shown as B).
Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 5 reps × 2 tasks, plugin `0.6.1`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 10 · runs: 20 · invalid runs: 0

## Task success

A 10/10 · B 10/10 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0432 | 0.0438 | +1.6% | 0.0001 | [-0.0007, 0.0008] | [-15.5%, +17.4%] |
| input tokens (incl. cache read/write) | 1,049,259 | 1,025,299 | -2.3% | -2,396 | [-18,967, 12,081] | [-18.1%, +11.5%] |
| cache-read tokens | 906,319 | 872,591 | -3.7% | -3,373 | [-17,249, 8,937] | [-19.0%, +9.9%] |
| output tokens | 11,028 | 9,154 | -17.0% | -187 | [-353, -37.5000] | [-32.0%, -3.4%] |
| peak context per call | 249,128 | 258,902 | +3.9% | 977 | [-2,070, 3,968] | [-8.3%, +15.9%] |
| turns | 49 | 43 | -12.2% | -0.6000 | [-1.3000, 0.0000] | [-26.5%, +0.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| huge_incident | 5 | 5 | 5 | +0.4% | -7.8% | 29→22 | 0/0 | 0 | 3 (0) | 13,242,482 |
| huge_inventory | 5 | 5 | 5 | +3.2% | +6.2% | 20→21 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
