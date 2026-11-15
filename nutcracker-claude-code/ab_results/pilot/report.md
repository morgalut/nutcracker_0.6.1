# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 1 reps × 5 tasks, plugin `0.2.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — 5 valid pairs < 10

Valid pairs: 5 · runs: 10 · invalid runs: 0

## Task success

A 5/5 · B 5/5 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.1437 | 0.1420 | -1.2% | -0.0003 | [-0.0008, 0.0001] | [-2.8%, +0.4%] |
| input tokens (incl. cache read/write) | 390,049 | 390,241 | +0.0% | 38.4000 | [-513, 383] | [-0.7%, +0.5%] |
| cache-read tokens | 354,937 | 355,203 | +0.1% | 53.2000 | [-322, 281] | [-0.5%, +0.4%] |
| output tokens | 2,044 | 1,888 | -7.6% | -31.2000 | [-70.4000, 3.4000] | [-17.2%, +0.8%] |
| peak context per call | 100,367 | 100,293 | -0.1% | -14.8000 | [-199, 109] | [-1.0%, +0.5%] |
| turns | 20 | 20 | +0.0% | 0.0000 | [0.0000, 0.0000] | [+0.0%, +0.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | B restore/grep calls | B outputs shrunk | B chars kept out |
|---|---|---|---|---|---|---|---|---|
| api_filter | 1 | 1 | 1 | -1.9% | +0.4% | 0 | 0 | 0 |
| build_warning | 1 | 1 | 1 | +0.6% | +0.4% | 0 | 0 | 27,199 |
| config_needle | 1 | 1 | 1 | -3.1% | +0.2% | 0 | 0 | 27,777 |
| failing_test | 1 | 1 | 1 | +1.3% | +0.6% | 0 | 0 | 0 |
| log_incident | 1 | 1 | 1 | -2.9% | -1.3% | 0 | 0 | 0 |

> **Warning:** the hook stored and replaced 2 outputs, but only 0 replacements appear in the transcripts. This Claude Code version may be ignoring `updatedToolOutput` for some tools; savings for those outputs are not real.

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
