# Dogfood: running Nutcracker on a real agent session

**Subject:** the 700-entry transcript of the session that built this library (≈344k tokens: user messages, tool calls with whole-file arguments, large tool outputs).
**Method:** load it into `NutCracker`, build a view under a token budget, then give the view (as a text file) to fresh Claude subagents that answer questions whose answers were only in the session. Graded by the author against known answers. Scripts: `docs/evidence/dogfood/`.

## Engine behaviour on the real session
| | before | now |
|---|---|---|
| Budget sweep | user messages were the first to be dropped | all 19/19 user messages kept at every budget tested |
| 344k-token session → view | — | 45k–133k tokens, build 8–58 ms |

## Round 1 (9 questions, 2 agents per condition)
Naive tail truncation 5.5/9 · Rev-4 engine 6/9 · new engine 9/9 (restore tool not offered).

## Round 2 (5 questions about details inside cleared tool output, 2 agents per condition)
| Condition | Scores | Mean |
|---|---|---|
| hints (gist), no restore tool | 2/5, 2/5 | 2.0 |
| no hints, restore tool | 2/5, 3/5 | 2.5 |
| hints + restore tool | 5/5, ~4.5/5 | ~4.7 |

Restore was actually used (8–13 calls per agent) and several agents exceeded the 8-call cap I set (so the cap is not a reliable control).
Without the hint, agents spent their restore calls guessing which entry held the detail and ran out (D1–D3 UNKNOWN). The hint cost ≈82 extra entries' worth of room (234 vs 316 entries in view).

## Caveats (read these)
n = 2 per condition; author-graded; the questions come from the same session that produced the view (contamination); no live provider API was called; subagents carry a Claude Code system prompt; agents occasionally broke the restore cap. Treat as directional, not a benchmark.

## What changed because of it
`user_importance` (default 1), `clear_inputs` (tool-call arguments), oldest-first clearing with headroom (`clear_down_to`), placeholder hints (`gist_chars`), `restore_tool()` / `run_restore_tool()`, `compact_oldest()`.

## Held-out benchmark and agent trial (added after Revision 6)
`evals/agent_bench.py` replays a seeded 300-turn session (8 planted facts, 3 user rules) the library has never seen. 3 seeds × budgets 15k/30k/60k, billed cost = cached prefix 0.1× / new 1.25× (`docs/evidence/agent_bench_sweep.json`).

| budget | policy | billed cost (M units) | cache-hit turns | facts visible / one restore away / invisible | rules kept |
|---|---|---|---|---|---|
| 30k | tail truncation | 8.60 | 27% | 0 / 0 / 8 | 0/3 |
| 30k | rev-5 defaults | 9.06 | 24% | 0 / 2.3 / 5.7 | 0/3 |
| 30k | new defaults | 1.96 | 92% | 0 / 8 / 0 | 3/3 |
| 60k | tail truncation | 16.12 | 33% | 0.3 / 0 / 7.7 | 0/3 |
| 60k | new defaults | 2.56 | 94% | 0 / 8 / 0 | 3/3 |
| 15k | tail truncation | 4.36 | 25% | 0 / 0 / 8 | 0/3 |
| 15k | new defaults | 3.75 | 41% | 0 / 2.7 / 5.3 | 3/3 |

Limitation found: at a tight budget (15k for ~900 entries) the placeholders themselves outgrow the budget and facts fall out of the view entirely. Needs placeholder collapse (compact_oldest on placeholders) — not built yet.

Agent trial (fresh seeded session, 5 token lookups + 2 rule questions, 2 agents/condition; a first attempt was void because my install broke the scripts): restore tool only 2/7 and 2/7 (agents could not tell which of ~hundreds of cleared results held a token; 1–2 blind restores each); restore + new `search_context` tool 7/7 and 7/7 in 1–2 calls. Caveat: the questions' wording ("deploy token for service-k") handed the agent a query that matched the planted line, so this overstates search on real, less guessable details.
