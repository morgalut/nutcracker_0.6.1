# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 5 tasks, plugin `0.3.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **INCONCLUSIVE** — cost CI crosses 0; add reps

Valid pairs: 15 · runs: 30 · invalid runs: 0

## Task success

A 15/15 · B 15/15 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.4393 | 0.4146 | -5.6% | -0.0016 | [-0.0042, 0.0002] | [-14.2%, +0.8%] |
| input tokens (incl. cache read/write) | 1,216,766 | 1,108,995 | -8.9% | -7,185 | [-16,449, 321] | [-20.3%, +0.4%] |
| cache-read tokens | 1,109,775 | 1,005,010 | -9.4% | -6,984 | [-15,824, 244] | [-21.4%, +0.3%] |
| output tokens | 6,092 | 5,420 | -11.0% | -44.8000 | [-104, 2.4667] | [-25.6%, +0.6%] |
| peak context per call | 302,752 | 299,756 | -1.0% | -200 | [-675, 117] | [-3.3%, +0.6%] |
| turns | 62 | 57 | -8.1% | -0.3333 | [-0.7333, 0.0000] | [-17.7%, +0.0%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | B restore/grep calls | B outputs shrunk | B chars kept out |
|---|---|---|---|---|---|---|---|---|
| api_filter | 3 | 3 | 3 | +0.1% | +0.3% | 0 | 0 | 0 |
| build_warning | 3 | 3 | 3 | -21.5% | -28.3% | 0 | 3 | 483,067 |
| config_needle | 3 | 3 | 3 | -0.9% | -0.1% | 0 | 3 | 570,291 |
| failing_test | 3 | 3 | 3 | +2.4% | +1.0% | 0 | 0 | 0 |
| log_incident | 3 | 3 | 3 | -3.4% | -7.3% | 0 | 0 | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
