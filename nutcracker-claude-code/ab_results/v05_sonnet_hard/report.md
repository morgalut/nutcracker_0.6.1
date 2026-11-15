# Nutcracker plugin: A/B in real Claude Code sessions

Model `sonnet`, Claude Code `2.1.325 (Claude Code)`, 3 reps × 4 tasks, plugin `0.5.0`. A = without plugin, B = with plugin. Same task + seed per pair; order alternated.

## Verdict: **PASS** — cost CI entirely below 0 and success non-inferior

Valid pairs: 12 · runs: 24 · invalid runs: 0

## Task success

A 12/12 · B 12/12 · pairs only A solved: 0 · only B solved: 0

## Provider-reported usage (sums over valid pairs; paired mean difference B−A with bootstrap 95% CI)

| metric | A | B | change | mean B−A | 95% CI | CI as % of A mean |
|---|---|---|---|---|---|---|
| cost (USD, provider-priced) | 0.5704 | 0.5335 | -6.5% | -0.0031 | [-0.0054, -0.0008] | [-11.3%, -1.8%] |
| input tokens (incl. cache read/write) | 1,389,433 | 1,311,241 | -5.6% | -6,516 | [-13,968, 250] | [-12.1%, +0.2%] |
| cache-read tokens | 1,260,541 | 1,192,234 | -5.4% | -5,692 | [-12,568, 601] | [-12.0%, +0.6%] |
| output tokens | 12,217 | 11,683 | -4.4% | -44.5000 | [-114, 37.0000] | [-11.2%, +3.6%] |
| peak context per call | 285,474 | 275,593 | -3.5% | -823 | [-1,558, -201] | [-6.5%, -0.8%] |
| turns | 63 | 61 | -3.2% | -0.1667 | [-0.5000, 0.1667] | [-9.5%, +3.2%] |

## Per task

| task | pairs | A ok | B ok | cost change | input change | turns A→B | subagent calls A/B | B restore/grep | B shrunk (deltas) | B chars kept out |
|---|---|---|---|---|---|---|---|---|---|---|
| incident_3svc | 3 | 3 | 3 | -9.7% | -7.7% | 16→16 | 0/0 | 0 | 1 (0) | 82,839 |
| lint_loop | 3 | 3 | 3 | -12.0% | -15.1% | 15→13 | 0/0 | 0 | 3 (0) | 131,851 |
| marathon | 3 | 3 | 3 | -1.6% | -0.1% | 20→20 | 0/0 | 0 | 0 (0) | 0 |
| multi_failure | 3 | 3 | 3 | -4.5% | -1.3% | 12→12 | 0/0 | 0 | 0 (0) | 0 |

## How to read this

- Token and cost figures are what Claude Code relays from the API (`result.modelUsage`), including every restore/grep call the model made.
- `peak context per call` is the largest single request; it shows headroom, not cost.
- Success is checked by a script against the files the agent left behind, never by the agent's own answer.
- Verdict rule (fixed in advance): PASS needs ≥10 valid pairs, a cost CI entirely below 0 and at most 1 net success loss.
