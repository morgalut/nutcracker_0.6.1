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
* **Telemetry fields** are identifiers only; errors never contain content.

## Known gaps (do not claim otherwise)
* Context state and handoff grants are process-local; nothing survives a restart except the audit file.
* Grant issue/revoke/consume are not durably audited; read denials are logged in memory only.
* Time sources are not authenticated.
* No scoped delegation, policy evaluator, or cross-tenant delegation (denied by design).
* Hashes detect corruption, not tampering. No keyed digests, no encryption at rest, no crypto-shredding.
* Privacy retention and erasure policy remain release blockers.
