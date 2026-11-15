# Nutcracker plugin: A/B in real Claude Code sessions

Model `haiku`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 1 tasks, plugin `0.5.1`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 3 valid pairs < 10

Valid pairs: 3 · runs: 6 · invalid runs: 0

## Task success

A 3/3 · B 3/3 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.0213 | 0.0214 | +0.5% | 0.0000 | [-0.0018, 0.0012] | [-25.9%, +16.7%] |
| input tokens (incl. cache read/write) | 808,201 | 760,013 | -6.0% | -16,063 | [-198,096, 76,354] | [-73.5%, +28.3%] |
| cache-read tokens | 740,870 | 681,759 | -8.0% | -19,704 | [-201,319, 72,558] | [-81.5%, +29.4%] |
| output tokens | 10,987 | 9,651 | -12.2% | -445 | [-690, -182] | [-18.8%, -5.0%] |
| peak context per call | 106,454 | 117,387 | +10.3% | 3,644 | [992, 6,702] | [+2.8%, +18.9%] |
| turns | 47 | 43 | -8.5% | -1.3333 | [-3.0000, 1.0000] | [-19.1%, +6.4%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| long_haul | 3 | 3 | 3 | +0.5% | -6.0% | 47→43 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
