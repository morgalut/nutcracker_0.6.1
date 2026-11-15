# Revision 4 — Nutcracker (2026-10-27)

Request: name "Nutcracker"; use previously rejected libraries; asyncio; optimization; Anthropic/Google libraries by default; "AI characterization".
Interpretation (not yet confirmed by the user): AI characterization = per-model profiles.

## Built
Rename (`nutcracker-ai` / `nutcracker_ai`); Python ≥ 3.10; default deps anthropic + google-genai; `ModelProfile`s; `AsyncNutCracker`; lazy `View`; `add_many`; `check`/`calibrate`; summarizers; mem0 and LlamaIndex bridges (extras); LLMLingua summarizer (extra); `signals` (entropy, bounded, trusted-only); Rust: `approx` flag, opaque-blob detector, Fx hashing, parallel counting, GIL release.

## Measured (2 vCPU, Linux, 100,000 entries of ~130 chars, Python 3.12)
| | Before (Rev 3 wheel) | Now |
|---|---|---|
| loop of single adds | 2.38 s | 2.16 s |
| `add_many` | n/a | 2.36 s (no faster than the loop on 2 cores; do not expect a speedup from it) |
| `build()` | 1.98 s incl. objects | 1.14 s, +0.30 s only if `items`/`excluded` are read |
| 4 sessions × 50k adds, async vs sequential | n/a | 2.56 s vs 4.38 s (1.7×) |
Rust planner/hash work: ~7% (build 270 → 250 ms at 100k). The big win was not creating 100k Python objects and not rendering the text report.

## Verification
`cargo fmt --check`, `clippy -D warnings`, `cargo test --workspace`: 154 passed. Python: 70 passed + 1 skip (3.13 with SDKs), 68 passed + 3 skips (clean installs of the wheel on 3.10, 3.11, 3.12, 3.13).

## Not verified
Live provider calls; non-Linux wheels; mem0/LLMLingua/LlamaIndex run for real (bridges tested with fakes that mirror their source-read signatures); async clients against the real SDKs.
