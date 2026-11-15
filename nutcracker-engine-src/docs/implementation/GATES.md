# Milestone gates and traceability (2026-10-27)

The design document uses several ID schemes (T###, R##, SCOPE/ITEM/VER/ASM/HAND/EVT/COST-###,
M2-/M3-... implementation IDs). This table maps the design's acceptance tests to the tests that
exist in this repository. "Partial" is stated where the design test asks for more than is built.

Status vocabulary: **Covered** (a test asserts the behavior), **Partial** (part of the behavior),
**Open** (not implemented or not tested), **n/a** (belongs to a later milestone).

## Milestone status

| Milestone | Scope | Gate status |
|---|---|---|
| M1 | Domain primitives, digest profile v1 | Verified (cargo). Content model still a placeholder (`Vec<u8>` payload) |
| M2 | In-memory transactional repository, ports | Verified. Not durable; idempotency, authz, audit-sink hook covered |
| M3 | Authorization, handoff, authorized read facade | Verified for in-process model. Grant audit, persistence, delegation **open** |
| M4 | Pure assembly planner | Verified. No tokenizer/serializer, no semantic sufficiency |
| M5 | Usage ledger, telemetry, audit/outbox | Verified as local prototypes. Not a billing source; single-process audit |

## Design test → implementation test

| Design ID | Behavior | Status | Tests |
|---|---|---|---|
| SCOPE-001 | Agent A reads agent B's private item → denied + denial audit | Covered (denial log is in-memory) | `m2_011`, `m3_016`, `agent_privacy::*` |
| SCOPE-002 | Same id in two tenants never cross-resolves | Partial (ids are UUIDs, no duplicate-id construction) | `m2_004` |
| ITEM-001 | Deterministic digest | Covered | `m1_digest_*` |
| ITEM-002 | Source immutable after commit | Partial (by construction: no mutation API; reads return clones) | — |
| ITEM-003 | Blob digest mismatch | n/a (blob refs not implemented) | — |
| VER-001 | Correction keeps old version retrievable | Covered | `m2_005`, `m3_021` |
| VER-002 | Concurrent same-generation updates: one winner | Covered | `m2_005` |
| VER-003 | Revision cycle rejected | Partial (predecessor/revision arithmetic enforced in `validate_commit`; no dedicated test) | — |
| ASM-001 | Denied item excluded with reason | Partial (authorization precedes candidates; exclusion reasons for budget/duplicate) | `m4_017`, `m4_003`, `m4_013` |
| ASM-002 | Pinned content over budget → typed error | Covered | `m4_002`, `m4_008` |
| ASM-004 | Same inputs → same assembly hash | Covered | `m4_001`, `m4_014` |
| ASM-003 | Cache-prefix impact | n/a (M6+) | — |
| HAND-001 | No authorization → rejected | Covered | `m3_001`, `m3_016` |
| HAND-002 | Expired grant denied | Covered (at consume and at read) | `m3_005`, `m3_019` |
| HAND-003 | Two concurrent one-use consumers: one wins | Covered | `m3_008` |
| HAND-004 | Extra version appended | Covered (grant covers only pinned versions) | `m3_021`, `m3_020` |
| EVT-001 | Duplicate key, same payload: one durable event | Covered | `m2_012`, `m2_017`, `m5b3_017` |
| EVT-002 | Duplicate key, different payload: conflict | Covered | `m2_003`, `m5b2_003`, `m5b3_017` |
| EVT-003 | Saturated queue: defined drop/backpressure + counter | Covered | `m5_006`, `m5_007`, `m5_016` |
| EVT-004 | Audit failure fails closed | Covered | `m2_016`, `m5b3_020` |
| COST-001 | Repeated provider callback: one entry | Covered | `m5_001`, `m5_008` |
| COST-002 | Estimate and reported both kept | Partial (both kept; no adjustment entry) | `m5_011`, `m5_012` |
| COST-003 | Overflow-safe cost math | Covered | `m5_005` |
| SNAP-001 | Historical snapshot after corrections | Open (no snapshot service) | — |
| SYNC-001 | Offline retry, no duplicate remote commit | n/a | — |
| SECURITY-001 | Secret never in default telemetry | Partial (identifier-only fields) | `m5_015` |
| BIND-001 | Cross-language fixtures | n/a | — |
| R01 | Create: head rev 1, one version, one audit | Covered (outbox via sink) | `m2_001`, `m5b3_019` |
| R04–R05 | Stale revision / race: one winner, no partial writes | Covered | `m2_002`, `m2_005` |
| R06–R07 | Idempotent replay / key reuse | Covered | `m2_003`, `m2_012`, `m2_013` |
| R08 | Failure before commit rolls back everything | Covered for validation/CAS/audit failures | `m2_002`, `m2_016` |
| R09 | Crash after commit: audit not lost | Partial (audit survives restart; context state does not) | `m5b3_019` |
| R10 | Duplicate outbox delivery deduped by event id | Open (consumer side) | — |
| R11 | Cross-tenant read/correction denied | Covered | `m2_004`, `m2_009`, `m2_010` |
| R12–R13 | Unauthorized / revoked handoff | Covered | `m3_016`, `m3_006`, `m3_018` |
| R14 | Coherent multi-item snapshot | Open | — |
| R15 | Assembly pins exact versions | Partial (planner references version ids) | `m4_017` |
| R26 | Retry after uncertain commit | Covered | `m2_013`, `m5b3_017` |
| R27 | Outbox failure: bounded retries, dead letter | Covered | `m5b2_006`, `m5b3_016` |
| T001–T009, T016, T018–T024 | Selection pipeline | n/a (M6) | — |
| OBS-001–005 | Stage records, reasons, manifests | Open (M6 prerequisite; `ExclusionReason::code` exists) | — |

## Gate to start M6 (deterministic selection)

All of these are now true or explicitly deferred:

- [x] M1–M5 verified with a real toolchain, with the exact gate commands.
- [x] Authorization precedes candidates: `AuthorizedReader` + `plan_authorized`.
- [x] Frozen byte digest profile for payloads and manifests.
- [x] Mandatory durable audit inside a commit (local mode).
- [ ] Passage granularity and tokenizer/serializer adapter (design §54 items 1–2) — decide before M6 fixtures.
- [ ] Durable grant issue/revoke audit.
- [ ] Single-transaction storage backend (SQLite) before shared mode or any durability claim.
- [ ] Decision on the lock-across-fsync trade-off (see REVISION_1, "does NOT claim" #2).

## Revision 2 (context manager and Python library)

| Behavior | Status | Tests |
|---|---|---|
| Nothing deleted; any entry restorable verbatim, digest-checked | Covered | `cm_002`, `cm_012`, `cm_022`, py `test_budget_drops_oldest…` |
| Pinned never dropped; required overflow is a typed error | Covered | `cm_003`, `cm_005` |
| Untrusted cannot be system/pinned; wrapper cannot be closed by payload | Covered (mutation-checked) | `cm_006`, `cm_007`, `cm_028` |
| Quarantine + taint propagation; summaries invalidated by tainted source | Covered (mutation-checked) | `cm_009`, `cm_010`, `cm_023` |
| Sticky, batched clearing; `clear_at_least`; `exclude_tools`; cache-prefix report | Covered | `cm_012`–`cm_017` |
| Tool call/result pairs never split | Covered | `cm_018`, `cm_019` |
| Journal replay is exact; forged saves rejected | Covered | `cm_027`, `cm_028` |
| Every entry accounted for exactly once; deterministic | Covered | `cm_030`, `cm_031` |
| Python wheel installs and passes tests on 3.11/3.12/3.13 (Linux x86_64) | Verified | `python/tests` |
| Windows/macOS/aarch64 wheels, PyPI publish | **Open** (workflow written, not run) | — |
| Relevance ranking, auto-summarization, provider tokenizers | **Not built** | — |

## Revision 5 gates (all must pass before a release)
| Gate | Command | Last result (Linux x86_64, 2026-10-27) |
|---|---|---|
| Rust | `cargo fmt --all -- --check`, `clippy -D warnings`, `cargo test --workspace` | pass; 157 tests |
| Source checkout | `maturin develop --release && pytest` in a clean venv | pass (100 + 3 skipped without optional SDKs) |
| Installed wheel, Python 3.10–3.13 | tests copied outside the tree, `python -I -m pytest` | 101 passed, 8 skipped on each |
| Safety evaluation | `python evals/adversarial.py` | exit 0; `docs/evidence/adversarial_results.json` |
| Release gate | `python tools/release_gate.py source` / `artifacts dist/` + `twine check` | pass |
| sdist | install from `.tar.gz` in a clean venv | pass (needs Rust toolchain) |
| Live providers | `NUTCRACKER_LIVE=1 pytest python/tests/live` | **NOT RUN** |
| Other platforms, GitHub workflows | CI | **NOT RUN** |
