# Context Engine

Framework-independent context management. Rust workspace; planned PyO3 Python SDK.

## Status (see `docs/implementation/REVISION_1.md` for evidence and limits)

Implemented and verified with `cargo` (107 tests): typed UUIDv7 ids and scope/actor primitives,
frozen digest profile, immutable linear versions, an in-memory transactional repository with
actor-authorized writes and an optional durable audit sink, handoff authorization with an
authorized read facade, a deterministic token-budgeted assembly planner, a usage ledger with
bounded telemetry, and a file-backed audit/outbox store.

Not implemented: provider tokenizers, retrieval/selection, CAG, FFSR, observability records,
evaluation runner, Python bindings, shared service, durable context storage.
Context state is **not durable**; do not use the ledger as a billing source.

## Validate
```bash
rustup toolchain install stable --profile minimal --component rustfmt --component clippy
cargo fmt --all -- --check
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
```
Requires Rust >= 1.89 (`context-audit` uses `File::try_lock`).

## Docs
`docs/implementation/` milestone records, `REVISION_1.md`, `GATES.md` (design-test traceability);
`docs/contracts/` canonicalization and security.
