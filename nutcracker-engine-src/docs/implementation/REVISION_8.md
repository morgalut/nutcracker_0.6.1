# Revision 8 — context fidelity for agents (v0.3.0)

## Why
Benchmarks Phase 3 → V5 never made the budget bind, yet Nutcracker lost 32–40 points of accuracy. The V4/V5 audits
logged the exact model inputs. Replaying them with the shipped wheel reproduced every recorded input byte for byte and
showed one cause: the agent-lab adapter stored every tool output with `document()`, so the calculator's result arrived
as `<untrusted source="document">…</untrusted>`. When the model's own pre-guessed answer was wrong, baseline adopted
the calculator result in 18/18 runs; Nutcracker in 7/19 (3 distinct cases; Fisher p ≈ 3e-5). Identical `NOT_FOUND`
outputs were also de-duplicated away. Separately, `build()` had no notion of relevance (priority = importance, then
recency), which the tight-budget simulation showed costs most of the evidence at 10–25% of full history.

## Changes
| Area | Change | Compatibility |
| --- | --- | --- |
| Policy | `wrap_label` (default `untrusted`; `data` recommended for agents). Both the configured label and `untrusted` are always neutralised inside content. | Default output unchanged |
| Policy | `keep_recent_max_tokens`: token cap on what `keep_recent` forces in; newest entry always kept. | Default `None` = unchanged |
| Engine | `build_with(Focus)` / Python `build(task=, query=, min_relevance=, query_weight=)`: BM25 of task + query terms, two hops through rare shared identifiers (γ 0.7), value per token `rel / (cost/mean)^0.6`, small recency prior; least-relevant tool results cleared first; `min_relevance` excludes with new reason `NOT_RELEVANT`. `task=""` = pinned user entries. | `build()` byte-identical (test `default_build_is_unchanged_by_build_with_none`) |
| Engine | `supersede(old, new)`: journaled op; old entry labelled `[SUPERSEDED by entry #new …]`, ranked ×0.15 under focus; cycle and self checks; survives save/load. `EntryInfo.superseded_by`. | New op; old sessions load unchanged |
| Search | Signed amounts (`-50`) and grouped thousands (`1,200` → `1200`) indexed whole. | Additive terms |
| Python | `NutCracker(trusted_tools=…)`: results of listed deterministic tools are trusted (unwrapped) unless `trust=` is given. | Default empty |
| Python | `integrations.json_actions.JsonActionSession`: one engine per run for JSON-action agents; real call/result pairs; output in the same text protocol. | New module |
| Diagnostics | `why_missing` reports `NOT_RELEVANT` with a suggestion. | Additive |
| Rust API | `Policy` gained two fields: struct literals need `..Default::default()`. | Minor break for Rust struct-literal users |

## Verification (this revision)
* Rust: 185 passed, 0 failed, 2 ignored (174 before + 11 new); `clippy -D warnings` clean; `fmt --check` clean.
* Python: 145 passed, 11 skipped (135 before + 10 new in `test_fidelity.py`).
* `evals/adversarial.py`: exit 0. New label fuzz: 896 payloads (14 tag forms × 4 injections × 4 placements × 2 carriers × 2 labels), 0 breakouts, restore exact.
* `tools/release_gate.py source`: PASS.
* Agent lab: 45 passed (incl. 6 new adapter-v2 tests). Replaying the 20 recorded V4/V5 control trajectories through the patched loop: 120/120 model inputs equal the baseline input after removing `<data>` tags; 20/20 calculator results identical to baseline; 0 `<untrusted>` tags; message counts match in 120/120 (v1: 111/120).
* Tight-budget simulation (200 seeded multi-hop sessions): required-fact sufficiency at 10 / 15 / 25% of full history — shipped behaviour 0 / 6 / 59.5%; `build(task, query)` 79 / 100 / 100%; with `min_relevance=0.3, keep_recent=1` 100% at all budgets using 932 tokens (4.5% of 20,551). Unambiguous (no unlabelled stale value) only with `supersede()`: 100%.
* Latency, `build()` vs `build(task, query)`: 1k entries 8.7 vs 7.6 ms; 5k 20.6 vs 20.8 ms; 20k 70.5 vs 73.6 ms; 50k 158 vs 166 ms.

## Not shown yet
No live model has been run against v0.3.0. Whether removing the `untrusted` wording restores accuracy is the prediction
of the V4/V5 evidence, not a measurement; run `agentlab.phase3 --adapter v1|v2` and the frozen replay to confirm.
Relevance raises exposure to on-topic injections (100% vs 20–60% for recency at tight budgets in the simulation):
relevance is not trust, keep quarantine and wrapping.
