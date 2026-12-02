# Security contract (revised 2026-10-27)

## Trust boundary
The tenant and principal come from the trusted authentication boundary, never from request data.
`Actor::from_trusted_boundary` is public because Rust cannot restrict it inside one workspace;
it, `MemoryRepository`, `HandoffRegistry` and `UnitOfWork` are **trusted-side** types and must never
be exposed to untrusted (e.g. Python or HTTP) callers. SDK checks do not replace service authorization.

## Enforced and tested
* **Tenant isolation** on every read and write. Unauthorized access is indistinguishable from
  absence (`Ok(None)`, empty list, `NotFound` on writes); authorization runs before conflict checks.
* **Agent privacy:** an agent-private scope is visible only to that agent or a same-tenant service.
* **Idempotency keys** are scoped by (tenant, principal); audit event ids and acks by tenant.
* **Handoff:** default deny, exact pinned versions, destination binding, expiry (<= 24 h), revocation,
  tenant policy revision, one-time/limited consumption. All of these are re-validated on every
  payload read through `AuthorizedReader`, not only at consume time.
* **Payload access** for handoffs goes through `AuthorizedReader`; `AuthorizedVersion` and
  `HandoffReceipt` cannot be constructed or widened by callers.
* **Planner input:** `plan_authorized` accepts only candidates derived from an `AuthorizedVersion`.
* **Mandatory audit:** with an `AuditSink`, a commit fails closed if the durable append fails.
  File-backed audit requires a local Unix filesystem. Audited construction on other targets
  fails before creating any audit files. Unaudited operation is available on those targets.
* **Uncertain audit commits.** A directory sync failure after replacement returns
  `AUDIT_UNCERTAIN` (`AuditUncertainError` in Python). The context change is not published.
  All clones block audit mutations and serve reads from the last confirmed snapshot.
  Save the session, call `close_audit()` to release the file lock and check the storage.
  Reload with the same audit path to reconcile from the snapshot on disk. A successful
  reopen after an actual I/O error cannot prove power-loss durability. The closed engine
  still supports reads, builds and saves. Its audited content writes return `AUDIT_UNAVAILABLE`.
* **Audited reload.** Audit configuration is not saved. In Rust use `load_with_audit_file`.
  In Python pass `audit_path` on each load, including async loads. The load validates and
  replays the journal before opening the audit file. It records one `context.session_loaded`
  event, or `context.session_loaded_unverified` for a session with no checksum. The subject
  is the SHA-256 of the journal operations. It excludes the policy and detects accidental
  corruption when a saved checksum is present. Anyone who edits the file can recompute it.
  An unverified digest identifies the operations that were loaded. A reload creates fresh tenant
  and repository item IDs. The audit file alone cannot link item IDs across reloads.
  For Python recovery, use `data = ctx.save()`, then `ctx.close_audit()`, then
  `ctx = NutCracker.load(data, audit_path=path)`. Pass any custom model, tokenizer,
  token counter or embedder again.
* **Audit delivery.** A record captures the intent recorded before publication. An uncertain
  operation or a crash may leave such a record for a change that never published.
  These records remain eligible for delivery. Uncertain leases or acknowledgements can
  lead to redelivery after reopening and lease expiry. Consumers must deduplicate
  by `(tenant_id, event_id)`.
* **Telemetry fields** are identifiers only; errors never contain content.

## Known gaps (do not claim otherwise)
* Context state and handoff grants are process-local; nothing survives a restart except the audit file.
* Grant issue/revoke/consume are not durably audited; read denials are logged in memory only.
* Time sources are not authenticated.
* No scoped delegation, policy evaluator, or cross-tenant delegation (denied by design).
* Hashes detect corruption, not tampering. No keyed digests, no encryption at rest, no crypto-shredding.
* Privacy retention and erasure policy remain release blockers.
