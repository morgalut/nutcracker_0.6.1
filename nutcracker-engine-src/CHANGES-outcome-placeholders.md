# Changes on top of 0.4.0: outcome placeholders

Changed files (all source, no binaries):
- crates/context-manager/src/redundancy.rs — new `outcome()` (+ `clean_line`, `is_signal`) and unit tests
- crates/context-manager/src/model.rs      — `ClearToolResults.outcome_chars` (default 0 = off)
- crates/context-manager/src/engine.rs     — slots keep an outcome hint; cleared placeholders add `It ended with: "..."`
- python/nutcracker_ai/types.py            — `ClearToolResults(outcome_chars=...)` in Python

Build: `pip install maturin && maturin build --release` (or `maturin develop`). Tests: `cargo test -p context-manager`.
