# Revision 1 — review and hardening of M1–M5 (2026-10-27)

Supersedes the "unverified" status lines in `M1.md`–`M5_BATCH2.md`. Those documents remain as
history; where they conflict with this file, this file wins.

## Verification (first run with a real toolchain)

Environment: `cargo 1.97.0`, Linux. Commands exactly as the gate defines them.

| Check | Before revision | After revision |
|---|---|---|
| `cargo fmt --all -- --check` | pass | pass |
| `cargo clippy --workspace --all-targets -- -D warnings` | pass | pass |
| `cargo test --workspace` | 54 passed | **107 passed, 0 failed** |
| Concurrency stress (CAS race, 50 identical retries, 100 one-use consumers) | n/a | 25 debug + 10 release repeats, 0 failures |

Per crate (after): domain 16, memory 17, auth 21, assembly 17, ledger 16, audit 20.

The 54 original tests all passed. They were not wrong; they simply did not probe the defects below.
Not verified: Windows/macOS, any MSRV other than the toolchain above, any real workload.

## How defects were validated

Reading code found candidates. A defect is only listed as "fixed" when a new test fails without
the fix and passes with it:

* Write-authorization and read-authorization tests were run against mutated code (check disabled)
  and failed as intended (`m2_009/010/011`, `m2_004/011`).
* `m3_011` (grant race) fails when the policy revision is read after pin verification.
* `m4_010` (deep chain on a 128 KiB stack) was run against the ORIGINAL planner from the archive:
  it aborts the whole process with `stack overflow`.
* Digest golden vectors were computed independently with Python `hashlib`, not with the Rust code.

## Findings and fixes

Severity: **S** security, **I** integrity/robustness, **P** product gap.

### M1 — domain
| # | Sev | Finding | Fix |
|---|---|---|---|
| 1 | I | No content digest on versions (INV-07 unmet) | `ctxeng.digest.v1` profile (`digest.rs`); `ContextVersion` carries a SHA-256 payload digest, verified on read |
| 2 | S | `require_scope` checked tenant only; agent-private scopes were not private | Agent-private scope readable only by that agent or a same-tenant service principal |

### M2 — memory adapter and ports
| # | Sev | Finding | Fix |
|---|---|---|---|
| 3 | S | Idempotency keys were **global**: tenant B reusing a key received tenant A's receipt (item/version ids) or a Conflict proving A's key existed | Keys scoped by (tenant, principal) |
| 4 | S | Write path had no actor: any holder of `begin()` could correct another tenant's item | `begin(&Actor)`; every commit authorizes against the stored item scope, **before** conflict checks |
| 5 | S | Cross-tenant read returned `AccessDenied` for existing ids and `None` for absent ones: an existence oracle | Unauthorized reads/writes are indistinguishable from absent |
| 6 | I | Commit cloned the entire state under the lock (O(n) per commit) | Validate + audit first, then infallible in-place publication |
| 7 | I | Audit event had no actor/time; no durable audit hook | Events stamped with actor and injected `Clock`; `AuditSink` port; sink failure fails the commit closed and does not burn the idempotency key |
| 8 | I | A replayed transaction that had already staged writes failed instead of returning the original receipt | Replayed commit returns the original receipt, publishes nothing |
| 9 | I | Key/digest/action length and charset unbounded | Bounded and validated |

### M3 — authorization and handoff
| # | Sev | Finding | Fix |
|---|---|---|---|
| 10 | S | **No authorized read path existed**; a receipt carried pins but nothing could turn them into payload, and raw repository reads bypassed grants | `AuthorizedReader` facade: `read_current`, `read_pinned`, `read_via_handoff`. Returns `AuthorizedVersion`, which has private fields and no public constructor |
| 11 | S | `HandoffReceipt` had public fields (forgeable/widenable) | Private fields, read-only accessors |
| 12 | S | Grant race: the policy revision was read **after** pin verification, so a grant could survive a policy invalidation that happened during `authorize` | Revision snapshotted before verification |
| 13 | S | Revocation/expiry/policy change only checked at `consume`, not at payload access | `resolve` re-validates everything atomically on every handoff read |
| 14 | I | Grant TTL and grant count unbounded | 24 h TTL cap, 100 000 live-grant cap, `purge_expired` |
| 15 | P | No denial trail | `DenialSink` + bounded in-memory log (ids and stable codes only) |
| 16 | I | Time was a caller-supplied number | Injectable `Clock` (`SystemClock`, `ManualClock`) used by the facade |

### M4 — assembly planner
| # | Sev | Finding | Fix |
|---|---|---|---|
| 17 | **S** | Recursive dependency traversal: a 9 000-deep chain aborts the process (stack overflow) | Iterative DFS; no recursion |
| 18 | I | Cycles reported as `MissingDependency`; cycles only among optional candidates surfaced late | Distinct `CyclicDependency`, detected up front for the whole graph |
| 19 | I | Optional loop cloned the selection set per candidate (O(n²)) | Incremental closure, no cloning |
| 20 | P | No manifest digest | `AssemblyManifest.digest` (domain `assembly.manifest`), order-independent, golden-sensitive tests |
| 21 | S | Planner inputs were "trusted by contract" | `plan_authorized` accepts only `AuthorizedCandidate`, buildable only from an `AuthorizedVersion` |
| 22 | I | Fan-out/label lengths unbounded | Caps: 256 dependencies per candidate, 256-char labels |

### M5 — ledger, telemetry, audit
| # | Sev | Finding | Fix |
|---|---|---|---|
| 23 | I | Receipt dropped the estimate and the model | Receipt keeps `model`, `estimated_input_tokens`, signed `estimate_error_tokens`, and `UsageStatus` (Unknown / Estimated / Reported) |
| 24 | I | Ledger and telemetry unbounded in practice | Ledger capacity (exact retries still resolve at capacity); `requeue_front` keeps order and counts what no longer fits |
| 25 | P | No way to total cost without treating unknown as zero | `tenant_totals` reports `unknown_cost_records` separately |
| 26 | S | Telemetry fields were free text (prompt smuggling) | Identifier-only charset |
| 27 | S | Two `AuditStore` handles on one file silently overwrote each other | Exclusive OS file lock; second open returns `Locked` |
| 28 | S | Audit event ids/acks were global across tenants (oracle) | Tenant-scoped composite keys; `ack`/`fail`/`status` take the tenant |
| 29 | I | No corruption detection beyond JSON validity | `ctxaudit.v2` header with SHA-256; bit flips and truncation → `Corrupt`; legacy v1 files migrate |
| 30 | I | A stale temp file from a crash wedged every later write | Removed under the exclusive lock |
| 31 | P | Audit/outbox not connected to context commits | `AuditStore` implements `AuditSink`; `MemoryRepository::with_audit_sink` makes audit mandatory and durable inside commit (tests `m5b3_019/020`) |
| 32 | I | Dead letters could never be recovered | `requeue_dead_letter` operator action |

### Defects in my own tests (found and fixed during this revision)
* `m5b3_019` asserted a same-key retry fails; it correctly returns the original receipt.
* `m5b3_020` renamed a directory shared with concurrently running tests (flaky). It now uses an
  isolated directory.

## What this revision deliberately does NOT claim

1. **Not "durable context".** Context state is still in memory. With an audit sink, the audit record is
   durable *before* publication, so after a crash the audit log may contain events for commits whose
   state was lost; it never lacks one for committed state. Retrying the same key resolves cleanly
   (`m5b3_017`).
2. **The repository lock is held across the audit fsync.** This guarantees audit order equals commit
   order but contradicts design §35 ("no lock across I/O"). Decision needed: accept for local mode, or
   move to a SQLite transaction (recommended before shared mode).
3. **`Actor::from_trusted_boundary` is still public.** Rust cannot restrict this within one workspace
   crate graph. Do not expose it, the repository, or the registry to untrusted callers. The SDK
   milestone must keep these out of the Python surface.
4. **Grant issue/revoke/consume are not durably audited**; only read *denials* are recorded, and only
   in memory. Handoff grants are process-local.
5. **No provider tokenizer.** Assembly token figures are still caller estimates (`estimate_only`).
6. **Digest profile covers byte payloads and manifests only.** JSON canonicalization remains unfrozen;
   cross-language parity claims stay blocked.
7. Ledger is not a billing source: price schedules are caller-supplied and unauthenticated; there is
   no append-only reconciliation adjustment entry.
8. `AuditStore` still rewrites the whole snapshot per write (O(history)) and is single-process.
9. Audit time and lease time are caller-/clock-supplied and unauthenticated.
10. `File::try_lock` requires Rust ≥ 1.89 (declared in `context-audit`); `rust-toolchain.toml` still
    says `stable` without a pin.

## Behavior changes that break callers

* `UnitOfWork::begin` now takes `&Actor`.
* Cross-tenant/forbidden reads return `Ok(None)` / empty instead of `AccessDenied`.
* `HandoffReceipt` fields are accessor methods.
* `AuditStore::ack/fail/status` take a tenant argument; `fail` no longer takes a time argument.
* `UsageReceipt` has new fields; `AssemblyManifest` has `digest`; `AssemblyError` has `CyclicDependency`.
* `RepoError` has `AuditUnavailable`; `LedgerError` has `CapacityExceeded`; `AuditError` has `Locked`.
