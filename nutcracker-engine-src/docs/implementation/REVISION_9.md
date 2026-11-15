# Revision 9 — long-term memory mechanisms (v0.4.0)

Source of the ideas: LongMemEval (Wu et al., ICLR 2025, arXiv 2410.10813). The paper splits memory into indexing,
retrieval and reading, and reports: storing rounds (not sessions or summaries) works best; indexing a value under its
text *plus* extracted facts ("K = V + fact") gives +9.4% recall@k and +5.4% accuracy; time-aware query expansion gives
+6.8-11.3% recall on temporal questions; structured (JSON) evidence with chain-of-note reading gives up to +10 points.
Nutcracker adopts the mechanisms, not the paper's pipeline: nothing below requires an LLM, a vector store, or the
benchmark, and every mechanism is off unless used.

## Changes (Rust core)
| Mechanism | API | Notes |
| --- | --- | --- |
| Search keys (key expansion) | `NewEntry.keys`, `add_keys(id, keys)` (journaled `AddKeys` op) | Indexed with the entry, never rendered: a bad or injected key can change ranking, never evidence. 64 keys x 2000 bytes max. Survive `correct()`. |
| Timestamps | `NewEntry.timestamp` (Unix s), inherited by later undated entries; `EntryInfo.timestamp`, `ViewItem.timestamp` | Dating a session's first message dates the session. |
| Time-aware focus | `Focus.time_range = [lo, hi]`, `time_strict` | Soft: out-of-range entries keep 10% of their relevance. Strict: excluded as `NotRelevant` unless pinned/required. Undated entries unaffected. |
| Knowledge updates | `NewEntry.version_key` | Adding an entry supersedes the newest earlier entry with the same key (same label/ranking as `supersede`). |
| Effective supersession (fix) | — | A supersession counts only while the newer entry is visible. In 0.3 a quarantined newer record still labelled the older one stale. |
| Evidence coverage | `Report.focus: FocusReport` (`coverage`, terms in history/view, strong entries) | idf-weighted share of the task's informative terms present in the view; < 0.5 adds a warning. A weak signal on paraphrased data (AUROC 0.55-0.70 below). |
| Stemming | `owns`→`own`, `pets`→`pet` (4-letter plurals; not `-ss/-us/-is`) | Found by the evaluation: multi-session questions ("what do I own") never matched "owns". |
| Journal compatibility | new `Add` fields are omitted when unused | Sessions saved by 0.3 load, rebuild byte-identical views (plain and focused) and re-save a byte-identical journal (12 frozen fixtures). |

Python: `add(timestamp=, version_key=, keys=)` (datetime/date accepted), `add_keys`, `NutCracker(key_extractor=)` +
`sync_keys()`, `build(time_range=, time_strict=)`, `nutcracker_ai.extractors` (model-backed: anthropic/openai/any
completion; offline `rules`), `nutcracker_ai.timeparse.range_for` (offline relative-date parser; returns None when
unsure), `nutcracker_ai.reading.evidence_json` + `CHAIN_OF_NOTE` (opt-in structured reading).

## Verification
* Rust 197 passed / 0 failed (185 before + 11 in `tests/memory.rs` + 1 stemming); clippy `-D warnings` clean; fmt clean.
  `tests/memory.rs` includes the 0.3 compatibility proof and 250 randomized sessions checking: budget respected, keys
  never in the view, tool pairs never split, no stale label while the replacement is hidden, pinned never dropped as
  not relevant, coverage in [0, 1], and save/load replay produces the identical view (plain and focused).
* Python 155 passed (145 + 10 in `test_memory.py`); adversarial suite exit 0; release gate PASS; agent lab 45 passed;
  V4/V5 trace replay unchanged (120/120).
* Multi-hop ticket simulation from 0.3: identical results.
* LongMemEval-format evaluation (`evals/longmemeval`, synthetic set in the official schema, 200 questions, ~4.5k-token
  histories; evidence turns all in view, 10% budget): recency 0.087, focus 0.362, + keys 0.700 (simulated extractor,
  recall 0.8) or 0.475 (recall 0.5, noisy), + time 0.362 (helps only at 5%: 0.300 → 0.331). Knowledge updates with
  keys 1.00; stale value shown unlabelled 0.97 → 0.15 with version keys. Offline `rules` extractor: no gain.
* Latency at 50k entries: `build()` 142 ms, `build(task=…)` 101 ms, + time range + min_relevance 83 ms; `add_many`
  ~15 µs/entry.

## Not shown
The real LongMemEval data could not be downloaded here (Hugging Face blocked); `evals/longmemeval/run.py` reads the
official `longmemeval_s_cleaned.json` unchanged. Key gains depend on the extractor; with a real model extractor they
must be measured on the real data. No end-to-end QA accuracy has been measured (needs an LLM reader and judge).
