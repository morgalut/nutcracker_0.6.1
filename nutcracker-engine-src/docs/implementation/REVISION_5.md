# Revision 5 — response to the independent audit of Revision 4 (2026-10-27)

Input: the audit (`REVISION_4_INDEPENDENT_AUDIT.md`, the transcript summary, the audited ZIP). The ZIP's source was byte-identical to Revision 4 apart from the added audit document (checked with `diff -r`).
Evidence levels as in the audit: **Reproduced** (run here, numbers below), **Code-confirmed**, **Unverified** (needs credentials, other OSes, or a person).

## Verdict on the audit's release decision
HOLD stays correct for a public release. What changed: three of the four blockers are removed and measured; two cannot be closed from this environment (live providers, non-Linux platforms) and one needs a person (license review).

## PR by PR
| PR | Audit finding | What was done | Status / evidence |
|---|---|---|---|
| PR-001 | pytest from a source checkout: 3 collection errors | `conftest.py` stops with the fix instead of import errors; `ImportError` from the package says to run `maturin develop`; `CONTRIBUTING.md`; CI job `source-checkout` | **Reproduced and fixed.** Fresh venv: before `maturin develop` → clear message; after → 100 passed, 3 skipped (optional SDKs not installed) |
| PR-002 | no LICENSE file | `LICENSE` (MIT text), `license = "MIT"` + `license-files`, release gate checks wheel and sdist contain it | Fixed in the artifacts (gate PASS). **Needs a person**: confirm MIT and the copyright holder line ("Nutcracker contributors" is a placeholder) |
| PR-003 | publish not gated on Python tests | `release.yml`: `publish` needs `release-gate` + `test-wheels` (every built wheel installed on its own OS for Python 3.10–3.13, tests run from outside the tree); `ci.yml` for PRs; `tools/release_gate.py` emits `RELEASE_GATE_FAILED` | Gate script **Reproduced** (it failed on real defects while I wrote it: stale name, missing evidence). Workflows are valid YAML and every command in them was run locally on Linux; **never run on GitHub** |
| PR-004 | no missing-fact diagnosis | `ctx.why_missing(text)` → `Diagnosis` with stage + stable code + entry id + action for each of 11 outcomes; `build(require=[...], strict=True)`; no stored text or needle in results; deterministic across save/load | **Reproduced** (tests for every code, replay equality, no-leak) |
| PR-005 | no live provider evidence | `python/tests/live/` (opt-in, call cap, records model/date/SDK versions to `docs/evidence/live_results.jsonl`); `thinking=True` now **refuses** tool histories instead of silently dropping provider state; `check(..., tools=)` counts tool schemas | **Unverified.** Harness collects and skips; never run (no keys here) |
| PR-006 | injection resistance not demonstrated | `evals/adversarial.py` (A1–A6), results in `docs/evidence/`; two real holes found and fixed (below) | **Reproduced**: 1,344 breakout cases: 768 breakouts before, **0** after; taint: 300 random graphs, recall 1.0, 0 false positives, 0 collateral. **Not measured:** whether any model obeys an injection (needs live calls) |
| PR-007 | `add_many` partial commits | Kept partial mode but made it explicit and resumable: error carries `.committed` and `.failed_index`; Python pre-validates types; docs corrected | **Reproduced** (fault injection at item 2, resume gives no duplicates). Atomic rollback was not built: the journal is append-only |
| PR-008 | profile drift, approximate counts | `ModelProfile.as_of/source/verified/matched_from`; `PROVIDER_PROFILE_STALE` after 90 days; whole-segment prefix match; `build_checked()` counts with the provider and rebuilds smaller, raising instead of returning an over-limit request; `fixed_overhead_tokens` | **Reproduced with fake provider clients** (2× undercount converges; impossible case raises). No live count |

## Defects found beyond the audit (all reproduced first, then fixed with a regression test)
1. **Wrapper breakout** — only lowercase `</untrusted` was escaped; `</UNTRUSTED>`, `</ untrusted>`, `<untrusted …>` forgeries passed through. 57% of the corpus broke out. Fixed in Rust (case-insensitive, whitespace-tolerant; `cm_048`). Cost: text that itself looks like an untrusted tag gets a backslash in the *view* (12 of 60 benign samples, all containing `<untrusted…`/`</untrusted…`); `restore()` is byte-exact.
2. **Tool-name markup in cleared placeholders** — the placeholder is not wrapped, and `tool=` carried the raw name (`x"><system>…`). Tool names can come from remote servers or model output. Now restricted to `[A-Za-z0-9:_.-]` (`cm_050`). 14 of 53 label cases violated before.
3. **Error messages echoed content** — serde errors from `add_many` quoted offending values (`invalid type: string "…"`). Now field names and line/column only; types are checked in Python first.
4. **Sessions were world-readable** (0644, fixed `.tmp` name) — now private (0600) via `mkstemp`, atomic replace, temp file removed on failure.
5. **`explain()` could describe another build** under concurrent `build()` calls (sequence number taken after the core call). Now one lock covers build, sequencing and rendering.
6. **Summarizer prompt** escaped only exact lowercase `</material>`.
7. **`build_checked` logic** — my first version tightened the wrong quantity and compared against the already-tightened limit; caught by its own test, rewritten to target the original limit.
8. **Prefix matching** — `claude-sonnet-50` resolved to `claude-sonnet-5`; now whole segments only.
9. **Version drift** — `__version__` was a literal; now read from the compiled core, and the gate compares it with `pyproject.toml`.
10. **Stale `dist/`** with old-name wheels shipped inside the project ZIP — removed; the gate fails if it is non-empty.
11. **macOS x86_64 runner `macos-13` is retired** — replaced; Linux aarch64 now builds and tests on a native ARM runner instead of being untested.
12. **Wheel tag** — the wheel built here is `manylinux_2_34` (needs glibc ≥ 2.34; Debian 11 / Ubuntu 20.04 are older). CI builds with the manylinux container; the delivered local wheel is for development. The sdist builds and installs from source (verified: needs a Rust toolchain).
13. **Tool schemas are invisible to the engine** and can use thousands of tokens — `check/build_checked(tools=)` and `fixed_overhead_tokens`.

## Still open (do not read the passing tests as more than they are)
* No live API call has ever been made. Counters, summarizers, bridges, `build_checked` and the Gemini/Anthropic shapes are tested against SDK types and fakes only.
* The adversarial numbers are **structural**: they show the wrapper cannot be forged and taint is complete. They say nothing about whether a model follows injected text inside a correctly wrapped block. Nutcracker does not detect injection semantically. A developer who marks a tool result `trust="trusted"` (allowed, explicit) bypasses the controls by design.
* The Rust crates were not re-audited line by line; only paths exercised by the findings were.
* Windows/macOS/ARM: unbuilt here. Python 3.13 free-threaded builds untested.
* `add_many` is not atomic; `async` methods run in threads (each call is atomic, the order between concurrent writers is not defined).
* Profiles remain a snapshot (`verified=False` for all).


## Post-release amendment: dogfood-driven changes (still 0.2.0, unreleased)
Defaults changed vs. the first Rev 5 build: `clear_inputs=true`, `clear_down_to=70%`, `gist_chars=96`, `user_importance=1`. Placeholders of untrusted results are now wrapped. A2 now requires one well-formed wrapper in both states. Evidence: `docs/evidence/dogfood.md`, `docs/evidence/adversarial_results_rev6.json` (A1 breakouts 0; A2 38 cases, 0 violations).
