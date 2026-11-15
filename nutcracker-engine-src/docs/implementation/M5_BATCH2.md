# M5 Batch 2 — persistent audit and outbox prototype

## Review first / architectural boundary

The existing `context-memory` M2 transaction commits versions, head, idempotency and a minimal audit event under a process-local mutex. It is NOT durable. M5 Batch 1 `context-ledger` is an in-memory usage ledger and bounded lossy telemetry queue. M3 still exposes privileged repository and actor construction paths. Therefore this additive batch deliberately does **not** claim that context commits and persistent audit are one transaction.

## Added

`context-audit` provides a single-process file-backed append-only logical audit history with a matching outbox entry persisted in the same atomic JSON snapshot replacement; scoped idempotency (tenant + caller key); lease tokens; retry, expiry, acknowledgement and dead-letter; restart/reopen replay; typed errors and no raw payload fields. A failed file write fails the append without updating in-memory state. Atomic file rename and file/directory fsync are used on a local filesystem.

## TDD contract cases

M5B2-001 reopen after commit; 002 exact replay; 003 conflicting replay; 004 lease/ack; 005 expired lease/reopen and stale ack rejection; 006 dead-letter after attempts; 007 invalid input; 008 corrupt persisted snapshot; 009 tenant-scoped idempotency; 010 ack without lease.

## Non-negotiable limitations

- **Not a transactional outbox for M2 context writes yet.** The file-backed audit/outbox transaction is independent of M2 in-memory writes. Must integrate one storage transaction (e.g. SQLite or PostgreSQL) before asserting fail-closed context writes with durable audit.
- **Not multi-process safe.** Multiple `AuditStore::open` handles on one path can overwrite one another. No advisory lock or CAS across processes. Only one process/instance should own the file. Use database backend for shared service.
- **Not an event stream exporter.** Caller is responsible for publishing leased events and invoking `ack` only after downstream confirmation. Delivery is at least once; downstream must deduplicate by event ID.
- **Snapshot rewrites are O(total audit history)** and not suitable for large-scale workloads. No retention/compaction, secure erasure, append-only tamper proofing or database migration.
- **Trusted time required.** Lease clock and timestamps are supplied by the caller; no authenticated wall-clock source.
- **Not a billing ledger** and not connected to M5 Batch 1 usage ledger. Correlation fields are intentionally minimal.
- **No Cargo execution** in authoring environment; tests are written but unverified. The user's local build is the verification gate.

## Verification

`cargo fmt --all && cargo fmt --all -- --check && cargo test --workspace && cargo clippy --workspace --all-targets -- -D warnings`

## Next gate

Implement storage transaction boundary containing context item/version/head + mandatory audit + outbox + scoped idempotency, with fault injection, crash/restart, concurrency and end-to-end denial tests before marking durable audit complete.


## Revision 1 (2026-10-27)
Verified with cargo 1.97.0 (fmt, clippy -D warnings, 107 tests) and hardened; the "unverified"/"no Cargo" statements above are historical. See `REVISION_1.md` for the findings, fixes and remaining limits, and `GATES.md` for traceability.
