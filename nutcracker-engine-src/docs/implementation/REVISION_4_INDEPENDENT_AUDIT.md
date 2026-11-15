# Revision 4 — Independent engineering audit (2026-10-27)

## Evidence boundary
This audit used the uploaded Revision 4 source ZIP, supplied Linux wheel, and FINAL_REPORT.md. Python 3.13.5 environment. No Rust toolchain was available, no live model-provider calls were made, and no cross-platform wheels were executed. Reported historical test results are not independently verified.

## Reproduced commands and results

1. `python -m pip install --no-deps nutcracker_ai-0.1.0-cp310-abi3-manylinux_2_34_x86_64.whl` — PASS (installation and import). `--no-deps` deliberately bypasses dependency resolution, so this is **not** a complete `pip install nutcracker-ai` verification.
2. Copy `python/tests` outside source tree, then `pytest -q tests` — **66 passed, 5 skipped** in 3.29s (installed wheel). Provider-specific optional tests skipped; no live provider API verified.
3. `PYTHONPATH=python pytest -q python/tests` inside source checkout — **3 collection errors**: local Python package shadows installed wheel but has no built `_core` extension. This is an environment/build workflow issue, not proof of a core implementation defect.
4. Smoke: construct `NutCracker(max_input_tokens=2000)`, add system/user messages, build, restore user content, explain — PASS. Explain reports estimated counts and identifies their limitation.
5. Rust `cargo test --workspace`, clippy, fmt — NOT RUN (`cargo` unavailable).

## Actionable PR queue

### PR-001 — Source checkout test workflow (P1; reproduced)
Problem: tests fail at collection when run against an unbuilt local package. Fix: document `maturin develop` or build/install the extension in a clean environment before running pytest; add CI job that performs exactly this workflow. Acceptance: clean checkout -> install build prerequisites -> `maturin develop` -> `pytest` completes; run an isolated installed-wheel test as a separate job.

### PR-002 — Explicit distribution/license gate (P1; code-confirmed)
Problem: `pyproject.toml` declares MIT, but the source tree contains no LICENSE file. Fix: add approved full license text and validate sdist/wheel license inclusion and package metadata. Acceptance: inspect built artifacts and run packaging checks. Do not publish before legal/license review.

### PR-003 — No release publishing without Python smoke/test matrix (P1; code-confirmed)
Problem: `.github/workflows/release.yml` runs Rust tests, then builds wheels, then can publish on a tag; there is no wheel-install + Python-test job in the publishing dependency chain. Fix: matrix-test each supported Python/platform combination with built wheel; make publish depend on tests. Acceptance: deliberately broken Python integration blocks publication.

### PR-004 — Fact-missing diagnosis (P0 feature gap; code-confirmed)
Problem: `explain()` describes selection, but there is no structured end-to-end diagnostic of whether a requested fact was ingested, retrieved, filtered, summarized, or omitted. Fix: introduce stable reason codes and a structured trace; avoid logging raw sensitive content by default. Acceptance: fixture with a required fact excluded under budget identifies stage and evidence ID; replay deterministically reproduces decision.

### PR-005 — Provider correctness gates (P0 external validation gap)
Problem: no live Anthropic/Google/OpenAI calls were verified in supplied report. Fix: opt-in integration tests with provider credentials and explicit spending limits; compare counted vs actual usage, verify request compatibility and multi-turn tool/thinking handling. Acceptance: measured results stored with model ID/date and SDK versions; unsupported conversation formats rejected, not silently modified.

### PR-006 — Adversarial context safety evaluation (P0 evidence gap)
Problem: wrapping untrusted text and taint tracking are useful controls, but do not establish prompt-injection prevention. Fix: create malicious tool-result, retrieved-document, summary-contamination, and trust-escalation fixtures; define measurable attack success, false positives, and source lineage. Acceptance: quarantining a source invalidates dependent summaries; no untrusted source can become system-level instruction through the API; publish actual evaluation numbers.

### PR-007 — Transactional add_many semantics (P2; code-confirmed contract)
Problem: `add_many` documentation says malformed entries are prevalidated, but rule violations during insertion leave earlier entries committed. Fix: provide an explicit atomic batch mode or retain partial mode with structured committed IDs and error index. Acceptance: fault injection at item N proves documented rollback or partial-commit behavior and makes retries safe.

### PR-008 — Model profile drift and budget accuracy (P1; code-confirmed risk)
Problem: model profile limits are hardcoded snapshots and default third-party token counting is approximate. Fix: versioned provider profiles with provenance and effective date; preflight check for tight budgets; warnings when stale/unknown. Acceptance: synthetic over-limit provider response fails closed or requests rebuild; no estimated count is labeled exact.

## Review checklist per PR
Every PR must provide: problem statement, severity and user impact, reproducible test or code-level evidence, affected file/line, smallest safe fix, regression test, performance baseline if relevant, security/privacy review, documentation update, and rollback plan. Alerts must distinguish test failures, estimated token-budget violations, provenance gaps, tainted-source reuse, and publish-gate failures. No claim of production readiness without running the release matrix and live provider integration tests.

## Release decision
**HOLD** for public production release. This is not a claim that all features are broken: the installed Linux wheel passed 66 tests and a smoke run. Release is blocked by unverified cross-platform behavior, absent license file, incomplete Python release gate, and no demonstrated adversarial or live-provider validation.
