# Nutcracker plugin: A/B in real Claude Code sessions

**Comparison:** B (shown as A) vs C (shown as B).
Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 5 reps × 2 tasks, plugin `0.6.1`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **PASS** — cost CI entirely below 0 and success non-inferior

Valid pairs: 10 · runs: 20 · invalid runs: 0

## Task success

A 10/10 · B 10/10 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0507 | 0.0438 | -13.5% | -0.0007 | [-0.0014, -0.0001] | [-28.6%, -1.1%] |
| input tokens (incl. cache read/write) | 1,179,119 | 1,025,299 | -13.0% | -15,382 | [-32,458, -358] | [-27.5%, -0.3%] |
| cache-read tokens | 1,002,050 | 872,591 | -12.9% | -12,946 | [-27,338, 293] | [-27.3%, +0.3%] |
| output tokens | 10,515 | 9,154 | -12.9% | -136 | [-221, -56.0000] | [-21.0%, -5.3%] |
| peak context per call | 283,257 | 258,902 | -8.6% | -2,436 | [-5,418, 36.1000] | [-19.1%, +0.1%] |
| turns | 48 | 43 | -10.4% | -0.5000 | [-1.0000, 0.0000] | [-20.8%, +0.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| huge_incident | 5 | 5 | 5 | -21.6% | -21.3% | 26→22 | 0/0 | 0 | 3 (0) | 13,242,482 |
| huge_inventory | 5 | 5 | 5 | +1.5% | +1.1% | 22→21 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
