# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 1 reps × 4 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 4 valid pairs < 10

Valid pairs: 4 · runs: 12 · invalid runs: 0

## Task success

A 4/4 · B 4/4 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1762 | 0.2008 | +13.9% | 0.0061 | [0.0000, 0.0136] | [+0.1%, +30.8%] |
| input tokens (incl. cache read/write) | 430,119 | 440,245 | +2.4% | 2,532 | [-24,274, 30,479] | [-22.6%, +28.3%] |
| cache-read tokens | 391,533 | 389,888 | -0.4% | -411 | [-28,574, 26,406] | [-29.2%, +27.0%] |
| output tokens | 4,058 | 3,589 | -11.6% | -117 | [-258, 24.0000] | [-25.5%, +2.4%] |
| peak context per call | 90,782 | 102,555 | +13.0% | 2,943 | [454, 5,432] | [+2.0%, +23.9%] |
| turns | 20 | 19 | -5.0% | -0.2500 | [-1.5000, 0.7500] | [-30.0%, +15.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| incident_3svc | 1 | 1 | 1 | +62.9% | +53.9% | 4→5 | 0/0 | 0 | 0 (0) | 0 |
| lint_loop | 1 | 1 | 1 | -4.7% | -0.0% | 5→5 | 0/0 | 0 | 1 (0) | 47,492 |
| marathon | 1 | 1 | 1 | +9.5% | -19.7% | 7→5 | 0/0 | 0 | 0 (0) | 0 |
| multi_failure | 1 | 1 | 1 | +9.2% | +3.5% | 4→4 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
