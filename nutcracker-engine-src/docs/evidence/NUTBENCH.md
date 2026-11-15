# NutBench — a benchmark the library has to survive

Everything here is reproducible from `evals/nutbench/` with the installed wheel. **No model is called** except by
`live_ab.py`, which needs your API key and was only run here against a scripted fake provider (it proves the harness
works, not how a real model behaves).

| script | what it does |
|---|---|
| `run.py` | 84 seeded tasks (7 families × 3 sizes × 4 seeds), 1,200 questions, configurations A–D, ablation of the search rankers, prompt-cache cost model |
| `scale.py` | CPU, memory and disk at 1k / 5k / 20k / 50k entries, p50/p95 latency, checked against a stated target |
| `robust.py` | error paths: fuzzed tool arguments, hostile text, budget overflow, threads, corrupt files, poisoned documents |
| `live_ab.py` | the same questions against a real provider (Anthropic), provider-reported token usage, paired bootstrap statistics |

## 1. What the agent can do (scripted agent, 1,200 questions)
Configurations: **A** full history · **B** newest messages that fit the budget · **C** Nutcracker view only · **D** view + `search_context`/`restore_context`.
Questions come in distances from the stored words: L0 exact, L1 shares identifier + words, L2 shares identifier + a stem, **L3 shares nothing but a nickname** (pure synonym), L4 hop (the question names the *call*, the answer is in the *result*).

| config | success | 95% CI | cost (k units) |
|---|---|---|---|
| A full history | 66.7% | 63.9–69.3 | 2072 |
| B truncation | 4.0% | 2.9–5.2 | 2592 |
| C view only | 18.9% | 16.8–21.2 | 1292 |
| D + old exact-match search | 77.2% | 74.8–79.5 | 1295 |
| **D + new ranked search** | **80.6%** | 78.3–82.8 | 1293 |
| D + new search + embedder (**fake**, see below) | 90.4% | 88.8–92.1 | 1296 |

Excluding the L3 pure-synonym questions: A 66.7% · B 3.9% · C 18.9% · D old search 95.5% · **D new search 100.0%**.
L3 stays at 19.1% for every lexical variant (the 19% is "the answer happened to be in the view"): **lexical search cannot bridge a synonym**. The optional embedder hook (off by default; you pass a function text→vectors) is the answer. Here it is exercised with `fake_embedder.py`, a lookup table that knows the benchmark's nicknames: L3 success 19.1% → 60.1% and recall@5 76.3% → 93.9%. **That proves the plumbing (chunking, batching, fusion, failure fallback), not the quality of any real embedding model, which was not tested.**

Split by whether full history fits a 200k window: where it fits (56 tasks) A is perfect (100%) and Nutcracker D reaches 80.8% at **31% lower cost** (214k vs 311k) — full history is the accuracy ceiling when it fits. Where it overflows (28 tasks, up to 267k tokens) A cannot run at all (0%), D reaches 80.2%.
Cost per correct answer: A 3108k · C 6831k · **D 1605k**.

**Honest reading of the old-search row:** the scripted agent falls back to a bare identifier query, which an exact scan handles; so the old search looks nearly as good *per task*. The real difference shows in a single natural query and in cost:

| single-query recall@1 (evidence not in view) | old exact | keywords | + cosine | + graph (all) |
|---|---|---|---|---|
| L0 exact | 100% | 97.4% | 98.3% | 98.3% |
| L1 shares words | **0%** | 88.0% | 89.3% | 89.3% |
| L2 paraphrase | **0%** | 97.0% | 98.3% | 97.9% |
| L3 synonym | 0% | 0% | 0% | 0% |
| overall MRR | 0.239 | 0.701 | 0.703 | **0.722** |

and in tool calls per question (2.04 → 1.04) and latency (below). The graph's value is the hop family: L4 success 14.6% (no tools) → 39.6% (keywords) → 22.9% (+cosine) → **100% (graph)**.

## 2. Local cost (this machine, one process, no background threads)
| entries | add/s | index | build p50 / p95 | search p50 / p95 | old scan p50 | save / load | session file |
|---|---|---|---|---|---|---|---|
| 1,080 | 7.2k | 0.6 MB | 14 / 15 ms | 0.5 / 1.2 ms | 32 ms | 0.03 / 0.19 s | 1.6 MB |
| 5,081 | 5.8k | 2.7 MB | 13 / 23 ms | 0.8 / 1.0 ms | 156 ms | 0.11 / 0.79 s | 8 MB |
| 20,080 | 7.2k | 10.7 MB | 33 / 59 ms | 3.9 / 5.5 ms | 2,203 ms | 0.32 / 2.2 s | 32 MB |
| 50,081 | 8.2k | 26.9 MB | **85 / 127 ms** | 15 / 21 ms | 12,829 ms | 0.95 / 6.7 s | 82 MB |

Target chosen by the maintainer ("relaxed / servers"): build p95 < 200 ms, search p95 < 50 ms, index < 500 MB. **Met at every size, including 50k.** (Earlier run at 50k: build p95 372 ms. Run-to-run variation of a repeat on this shared machine was 127–167 ms p95.)
What changed: (1) a Rust fast path plans sessions whose candidates have no dependencies directly (differentially tested against the general planner), with memoized clearing costs; (2) the `excluded` list (almost every entry at 50k) crosses into Python as parallel columns instead of one JSON object per row. Load time is **not** improved: a 50k-entry session still takes ~6.7 s to load because every operation is re-validated and re-indexed. Search is ≈800× faster than the old scan at 50k.
Index memory is small (≈0.5 KB per entry). In the per-turn simulation (15,712 builds) build p50 was 4.6 ms, p95 13 ms.

## 3. Errors (the part that found real bugs)
`robust.py`: 8 checks; the first run found **three real defects, all fixed**:
1. A lone surrogate (`"\ud83d"`, e.g. a truncated emoji from a model) anywhere in text raised a raw `UnicodeEncodeError` (90 of 6,000 fuzzed tool calls). Now: stored text → typed `InvalidEntryError` with the fix in the message; queries/needles → cleaned.
2. A session file with invalid UTF-8 raised raw `UnicodeDecodeError` (28 of 300 corrupted files). Now `BadSessionError`.
3. A bit-flipped session file could **load silently** with changed content (21 of 300). Saved sessions now carry a SHA-256 checksum; 300/300 corruptions are caught. Files saved before this still load.
Also: an early search iteration let the graph channel push noise above the true answer (recall@1 fell 83% → 52%); caught by the ablation, fixed by making the graph a bounded bonus. Current results: 0 unexpected failures in 6,000 fuzzed tool calls, 2,000 hostile search queries, 8,400 adds + 232 searches + 41 builds across 6 threads, determinism across save/load, quarantine removes a poisoned document from search, restore and derived summaries.

**Budget overflow, fixed by design (maintainer chose "degrade, then warn"):** `build()` used to raise `BudgetExceededError` when the entries that must stay (recent turns, pinned) exceeded the budget — 43 of 15,712 builds. Now the largest recent tool results/arguments are shortened for that build only (not sticky, still restorable), the report says `Degraded`, and the alert `BUDGET_DEGRADED` fires. Result: 0 raised builds in 15,712. If even that cannot fit (pinned/user/assistant text alone is too big) a typed `BudgetExceededError` is still raised and the session stays usable.

## 4. Not measured
Real-model accuracy (live harness untested against a provider), real prompt-cache behaviour (cost uses a 0.1×/1.25× model), non-Linux builds, 100k-entry sessions, CPU usage under load beyond the single-thread timings, retrieval quality with a real embedding model.
