# File ledger — Revision 1 (2026-10-27)

Generated from the working tree after verification (`cargo fmt --check`, `clippy -D warnings`, 107 tests). `Cargo.lock` is committed but omitted here.

| File | Lines | SHA-256 (first 12) |
|---|---:|---|
| `.gitignore` | 7 | `5fef07e2e988` |
| `Cargo.toml` | 2 | `cdb6876c15b7` |
| `DESIGN.md` | 2197 | `3275df7f19bf` |
| `README.md` | 28 | `4de0bdf7b7b2` |
| `crates/Cargo.toml` | 3 | `0d188fd5e06a` |
| `crates/context-application/Cargo.toml` | 7 | `7fdd44e858a6` |
| `crates/context-application/src/clock.rs` | 39 | `a2a42c1b74fa` |
| `crates/context-application/src/lib.rs` | 2 | `ac4a3d93f243` |
| `crates/context-application/src/ports.rs` | 101 | `4d7777fde886` |
| `crates/context-assembly/Cargo.toml` | 14 | `651eab1ee8fa` |
| `crates/context-assembly/src/lib.rs` | 344 | `31ec013515dc` |
| `crates/context-assembly/tests/assembly_contract.rs` | 262 | `188a2bf93c22` |
| `crates/context-audit/Cargo.toml` | 19 | `3c616cc6ee9a` |
| `crates/context-audit/src/lib.rs` | 404 | `38d64eb8e259` |
| `crates/context-audit/tests/audit_contract.rs` | 355 | `c3af2bd2c2e0` |
| `crates/context-auth/Cargo.toml` | 10 | `e93ee16b9325` |
| `crates/context-auth/src/lib.rs` | 514 | `dfac0f5f593d` |
| `crates/context-auth/tests/handoff_contract.rs` | 533 | `8f72343a8976` |
| `crates/context-domain/Cargo.toml` | 14 | `22ae37ae418f` |
| `crates/context-domain/src/digest.rs` | 71 | `7997d5a1b915` |
| `crates/context-domain/src/errors.rs` | 32 | `e1fc98d07442` |
| `crates/context-domain/src/events.rs` | 25 | `c7b650ae938a` |
| `crates/context-domain/src/head.rs` | 35 | `8c3d8a45dfd0` |
| `crates/context-domain/src/ids.rs` | 62 | `34e1e0fee984` |
| `crates/context-domain/src/item.rs` | 37 | `60efaecbd6c2` |
| `crates/context-domain/src/lib.rs` | 10 | `0b34f7e25e60` |
| `crates/context-domain/src/scope.rs` | 145 | `15c402fca6b8` |
| `crates/context-domain/src/version.rs` | 78 | `9e74d449d7f9` |
| `crates/context-domain/tests/digest_contract.rs` | 68 | `9baace44a8d9` |
| `crates/context-domain/tests/errors_contract.rs` | 12 | `5457c20b2c4d` |
| `crates/context-domain/tests/ids_contract.rs` | 26 | `6f432d0bbeaa` |
| `crates/context-domain/tests/scope_contract.rs` | 79 | `28b1cadcc773` |
| `crates/context-ledger/Cargo.toml` | 7 | `587535886b7b` |
| `crates/context-ledger/src/lib.rs` | 398 | `b331af179687` |
| `crates/context-ledger/tests/ledger_contract.rs` | 267 | `a6ab86a77659` |
| `crates/context-memory/Cargo.toml` | 7 | `ed8cd192a23e` |
| `crates/context-memory/src/lib.rs` | 2 | `e9ef4f9397e8` |
| `crates/context-memory/src/repository.rs` | 511 | `28c18d5b78a3` |
| `crates/context-memory/tests/transaction_contract.rs` | 395 | `0bddbe1e0e18` |
| `docs/adr/ADR-0001-core-and-contracts.md` | 4 | `33594ee3ca89` |
| `docs/contracts/canonicalization.md` | 33 | `61eab040c463` |
| `docs/contracts/errors.md` | 2 | `aa270dd41f3b` |
| `docs/contracts/evaluation.md` | 2 | `cfa5b091a6c5` |
| `docs/contracts/inspection.md` | 2 | `5aac14b115d6` |
| `docs/contracts/security.md` | 29 | `94ed9e69adb6` |
| `docs/implementation/GATES.md` | 77 | `aac8bc227c85` |
| `docs/implementation/M0.md` | 3 | `28289b77fe7a` |
| `docs/implementation/M1.md` | 27 | `5a444bd2e115` |
| `docs/implementation/M2.md` | 39 | `6fa456602590` |
| `docs/implementation/M3.md` | 33 | `7070a1e5e076` |
| `docs/implementation/M4.md` | 27 | `33e13bcdfb54` |
| `docs/implementation/M5.md` | 39 | `56018e35c877` |
| `docs/implementation/M5_BATCH2.md` | 35 | `c474fc60ab24` |
| `docs/implementation/REVISION_1.md` | 126 | `7ac51a91a0f8` |
| `rust-toolchain.toml` | 4 | `7458b2d74495` |
| `schemas/evaluation-case.schema.json` | 31 | `e888cc63ccc7` |
| `schemas/stage-execution.schema.json` | 38 | `3bc6eddc18a7` |
| `tests/fixtures/README.md` | 2 | `a1e07adc2daa` |
| `tests/fixtures/canonical/invalid_numeric.json` | 1 | `95fd8adec145` |
| `tests/fixtures/canonical/valid_text.json` | 5 | `d173f5e5fe33` |
| `tests/fixtures/evaluation/context_only.json` | 11 | `c138e6455459` |
| `tests/fixtures/evaluation/label_leakage.json` | 9 | `b5e5ed368839` |

## Superseded records
The earlier ledger variants (`FILE_LEDGER copy.md`, `FILE_LEDGER.md.tmp`) disagreed with each other and are removed. History per milestone is in the `M*.md` files and `REVISION_1.md`.

## Revision 2 additions (2026-10-27)

| Path | Purpose |
|---|---|
| crates/context-manager/src/{lib,engine,model,view,error,tokens}.rs | Lossless view engine: journal (`apply`), taint, summaries, sticky clearing, planner integration, report/explain |
| crates/context-manager/tests/manager.rs | 37 tests (cm_001–cm_037) |
| crates/context-python/{Cargo.toml,src/lib.rs} | PyO3 binding (`nutcracker_ai._core`), JSON out, `CoreError(code, message)` |
| python/nutcracker_ai/{__init__,engine,types,errors}.py, py.typed | Public Python API |
| python/tests/test_engine.py | 25 pytest tests |
| pyproject.toml | maturin build config (abi3-py39) |
| .github/workflows/release.yml | Wheel matrix + sdist + PyPI trusted publishing (NOT executed) |
| examples/agent_loop.py | Runnable demo without an API key |
| docs/research/context-management-landscape.md | Vendor/literature research with sources |
| docs/implementation/REVISION_2.md | Evidence and limits for this revision |
| docs/ENGINEERING.md | Previous README (milestone status, validation commands) |
| README.md | Now the pip-facing README |

## Revision 3 additions (2026-10-27)

| Path | Purpose |
|---|---|
| crates/context-manager/src/tokenizer.rs | Offline OpenAI token counts (`tiktoken-rs`, optional feature) |
| crates/context-manager/src/redundancy.rs | DEFLATE-ratio repetition flag (`flate2`) |
| python/nutcracker_ai/counters.py | Token counters: builtin, tiktoken, Hugging Face, Anthropic, Gemini |
| python/nutcracker_ai/providers.py | `to_anthropic/openai/gemini`, `anthropic_count`, `gemini_count` |
| python/nutcracker_ai/integrations/langchain.py | LangChain message bridge |
| python/tests/test_integrations.py | 20 tests incl. SDK-type validation |
| docs/research/libraries-and-provider-allowances.md | Library survey, provider capabilities, rejected proposals |
| docs/implementation/REVISION_3.md | Evidence and limits |
| docs/FINAL_REPORT.md | Staged final report |

## Revision 4 (Nutcracker)
| File | Purpose |
|---|---|
| python/nutcracker_ai/engine.py | `NutCracker` (sync), profile-driven defaults, `add_many`, `check`, `calibrate`, `compact_with` |
| python/nutcracker_ai/aio.py | `AsyncNutCracker` |
| python/nutcracker_ai/profiles.py | `ModelProfile` registry (Claude, Gemini, gpt) |
| python/nutcracker_ai/signals.py | bounded entropy bonus (trusted only) |
| python/nutcracker_ai/summarizers.py | Anthropic/Gemini (sync+async), truncate, LLMLingua |
| python/nutcracker_ai/integrations/{mem0,llamaindex}.py | memory and retrieval bridges (untrusted) |
| python/tests/test_nutcracker.py | 26 tests for the above |
| crates/context-manager/src/redundancy.rs | repetition + opaque-blob detectors |

## Revision 5 (audit response)
| File | Purpose |
|---|---|
| LICENSE, CONTRIBUTING.md, .gitignore | license text, supported workflows, ignores |
| .github/workflows/{ci,release}.yml | PR gate; release with gate + installed-wheel matrix before publish |
| tools/release_gate.py | source and artifact checks; emits RELEASE_GATE_FAILED |
| evals/adversarial.py | structural safety evaluation (A1–A6) |
| docs/evidence/*.json | stored results (after, and Revision 4 before the fixes) |
| python/nutcracker_ai/diagnostics.py | Diagnosis, Finding, Alert |
| python/tests/test_audit_fixes.py, tests/conftest.py, tests/live/ | regression tests; friendly source-checkout failure; opt-in live harness |
| docs/implementation/REVISION_4_INDEPENDENT_AUDIT.md, REVISION_5.md | the audit and the response |
| crates/context-manager/src/search.rs | local hybrid retrieval: BM25 + cosine + connection graph |
| evals/nutbench/{tasks,run,scale,robust,live_ab}.py | the benchmark (see docs/evidence/NUTBENCH.md) |
| docs/evidence/nutbench_*.json/txt, NUTBENCH.md, live_ab_dry_run_sample.jsonl | its results |
| python/tests/test_search_and_bench.py, test_agent_loop_fixes.py | search, error-path and harness smoke tests |
| evals/nutbench/fake_embedder.py | deterministic stand-in embedder for tests and the benchmark (not a real model) |
