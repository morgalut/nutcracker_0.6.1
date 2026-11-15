# Revision 2 — context manager and `contextkeep` Python library (2026-10-27)

Goal (from the request): a pip-installable Python library that manages large contexts without losing
information or context poisoning, where every choice makes life easier for the developer.
Research basis: `docs/research/context-management-landscape.md`. Design: `DESIGN.md` addendum v0.8.

## Verification (Linux x86_64, cargo 1.97, maturin 1.15)

| Check | Result |
|---|---|
| `cargo fmt --all -- --check` | pass |
| `cargo clippy --workspace --all-targets -- -D warnings` | pass |
| `cargo test --workspace` | 144 passed (107 previous + 37 new), 0 failed |
| `maturin build --release` | abi3 wheel `contextkeep-0.1.0-cp39-abi3-manylinux_2_34_x86_64.whl` |
| Clean venv install of the wheel + `pytest python/tests` | 25 passed on Python 3.11, 3.12, 3.13 |
| `pip install` of the sdist (builds from source) in a clean venv | works (~30 s, needs Rust ≥ 1.89) |
| `examples/agent_loop.py` | runs |

Mutation checks (production code altered, tests must fail): removing the `</untrusted` escape fails `cm_007`;
disabling taint propagation fails `cm_010` and `cm_023`.

## Changes to existing crates
* `context-assembly`: `MAX_CANDIDATES` 10 000 → 100 000 (large contexts). Existing test `m4_016` unchanged and passing.
* Removed a stale `crates/Cargo.toml` (an old duplicate workspace file from the archive that broke `maturin`). Moved aside, not deleted.

## Defects found in my own work while building
| Found by | Issue | Fix |
|---|---|---|
| Python test | `ContextEngine(1000)` failed: default `reserved_output_tokens` (1024) exceeded the window | Default is now `min(1024, max_input_tokens // 4)` |
| Running the example | The original user task was silently dropped for budget | Build now warns ("pin the ones that define the task"); README and example pin the task. Not changed: dropping by recency stays the default |
| clippy | two lints in `explain()` | rewritten |
| Own tests | `cm_002`, `cm_012`, py `errors_typed` had wrong expectations (budget too small / wrong count) | tests corrected; behavior was right |

## Known limits (not hidden)
1. Only Linux x86_64 was built and tested. The CI workflow for other platforms and PyPI publishing has **not been run**.
2. License: `pyproject.toml` says MIT as a placeholder; there is no LICENSE file. Decide the license before publishing.
3. The name `contextkeep` was free on PyPI when checked; re-check at publish time (`context-engine` is taken).
4. Token counts are estimates unless the caller supplies `token_counter` or `tokens=`; reports flag this.
5. Pin/unpin/quarantine/release are journaled and replayed but are not written to the durable audit sink (only content creation/revision is).
6. Session files contain your text in clear JSON; there is no encryption or integrity signature on `save()` files (replay re-validates rules, but a forged file with valid ops is accepted).
7. No relevance ranking, automatic summarization, provider tokenizers, external memory store or durable storage.
8. `build()` re-reads and re-renders included entries each call (fine at the tested scale: 20 000 entries in a few seconds including inserts; not benchmarked beyond that).
9. Wrapping untrusted content is a convention for the model, not a security boundary.
