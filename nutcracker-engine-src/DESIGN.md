# Context Engine — Architecture Design v0.6

**Status:** v0.6 design approved for review only: adaptive optional FFSR, deterministic fallback, token-aware evidence selection. No implementation approved.  
**Decision:** Hybrid: embedded Rust engine plus optional shared context service.  
**Distribution:** Python/PyPI first; TypeScript/npm next.  
**Date:** 2026-10-27

## 1. Purpose and scope

Provide a framework-independent context-management engine for LLM applications and multi-agent systems. Capture context ingress, selection, transformations, model egress, tool results, agent handoffs, lineage, token usage, costs and traceable decisions. Keep the source history separate from assembled prompts. Local use must not require a server.

**Non-goals:** agent orchestration, vector search engine, LLM provider, full observability backend, or guaranteed visibility into uninstrumented external calls.

## 2. Decision record ADR-001 — Hybrid topology

**Approved:** A single Rust domain core is embedded in application processes via PyO3 (Python) and NAPI-RS (Node). Optional shared service exposes authenticated HTTP/gRPC endpoints and durable persistence for distributed context and audit. The same canonical schemas and policy semantics apply to both deployment modes.

**Local mode:** Rust core + in-memory store, optional SQLite; local event ledger and bounded telemetry exporter. **Shared mode:** client-side Rust core + remote synchronization and authoritative service store, initially PostgreSQL, optionally Redis for transient coordination. **Offline:** local context works; remote writes must use explicit buffering/retry policy and expose sync state.

**Consistency boundary:** Single-process local operations may be strongly ordered. Cross-service shared context requires version checks, idempotency keys, and explicit conflict handling; do not claim globally linearizable updates without a corresponding protocol. Tenant authorization must be revalidated server-side, not trusted from SDK metadata.

```text
Python / TypeScript apps and agent frameworks
               |                    |
         PyO3 SDK               NAPI-RS SDK
               +---------+----------+
                         |
              Embedded Rust Domain Core
        registry | policy | assembly | lineage
        budgets  | usage  | event contracts
               /                    \
      Local storage                Bounded telemetry queue
      Memory/SQLite                 Tokio worker -> OTLP
               |
        Optional sync adapter (HTTP/gRPC, authenticated)
               |
        Shared Context Service
     authz | versioning | idempotency | audit queries
               |
        PostgreSQL + optional Redis
```

## 3. Core domain model boundaries

### 3.1 ContextScope
`tenant_id`, `application_id`, `session_id`, optional `workflow_id`, `agent_id`, `principal_id`, `visibility`, `permissions`. Scope is required for every read/write. Access control is checked at selection and handoff, not only ingestion.

### 3.2 ContextItem
Immutable item representing a source or derived fact/message/tool output. Fields: `item_id`, `schema_version`, `scope`, `kind`, `role` (where applicable), `parts`, `source_ref`, `created_at`, `sensitivity`, `trust_level`, `metadata`, `content_digest`. Parts are typed (`text`, `json`, `tool_call`, `tool_result`, `document_ref`, `binary_ref`, `image_ref`, `audio_ref`, `video_ref`). Binary payloads are referenced rather than embedded by default. Distinguish content provenance from authority: a retrieved document cannot become a system instruction.

### 3.3 ContextVersion
Immutable version identifier, parent version IDs, operation (`append`, `redact`, `summarize`, `correct`, `expire`, `merge`), policy version, actor, timestamp and digest. Treat redaction/summary as new derived items or versions, not in-place rewriting of the audit history. Deletion/retention policies must also cover the underlying content store and derived copies; a digest is not proof of compliant deletion.

### 3.4 ContextSnapshot
Consistent view of a scope at a version/watermark: ordered item references and manifest digest. Snapshot is not the full history; it supports deterministic replay when policy, tokenizer and external dependency versions are pinned.

### 3.5 ContextAssembly
An immutable model-request artifact: `assembly_id`, `scope`, `request_id`, `model`, `provider`, `policy_version`, `tokenizer_version`, `snapshot_id`, ordered selected item IDs, excluded item IDs with reasons, estimated token budget, serialized payload digest, and creation time. Distinguish assembled content from actual wire payload; adapters must capture final outgoing digest and any provider-specific changes.

### 3.6 PolicyDecision
`decision_id`, `policy_version`, `item_id`, `action` (`include`, `exclude`, `redact`, `truncate`, `summarize_candidate`, `reject`), `reason_code`, `rule_id`, `inputs_digest`, and result. Keep policy deterministic where possible; semantic relevance and LLM summaries are separately measured, non-deterministic operations.

### 3.7 ContextEvent
Versioned envelope: `event_id`, `event_type`, `occurred_at`, `trace_id`, `span_id`, `parent_span_id`, `correlation_id`, `causation_id`, `scope`, `actor`, `item_refs`, `operation_id`, `outcome`, and safe attributes. Use durable events for audit and sampled OpenTelemetry for diagnostics; they have different reliability guarantees. Enforce idempotency for replay.

### 3.8 UsageRecord and CostEntry
Provider/model, request ID, usage source (`estimate`, `provider_reported`, `reconciled`), input/output/cached/reasoning token categories as available, price table/version/effective date, currency, decimal amount, and attribution to assembly/span/agent. Unknown is not zero. Cost entries should support correction/reconciliation rather than destructive overwrite.

### 3.9 AgentHandoff
`handoff_id`, `source_agent`, `destination_agent`, `scope`, `selected_item_refs`, `policy_decision_refs`, `source_snapshot_id`, `destination_snapshot_id`, `trace_context`, `status`. Deny cross-tenant and unauthorized scope transfers. Never implicitly share entire histories.

## 4. Lifecycle and event boundaries

```text
INGEST -> VALIDATE -> CLASSIFY -> PERSIST -> SELECT -> POLICY -> BUDGET
 -> ASSEMBLE -> PROVIDER_SEND -> PROVIDER_RECEIVE -> USAGE_RECONCILE
 -> DERIVE / ARCHIVE / EXPIRE
```

Each instrumented ingress and egress emits a correlated event and optional span; record provenance and payload fingerprints without storing raw sensitive content in telemetry by default. Support tool request/response, RAG retrieval, agent handoff, streaming chunks and failures/cancellations. Coverage is measured; uninstrumented paths cannot be guaranteed observable.

## 5. Context selection and prompt construction

1. Resolve tenant and actor authorization.
2. Load a consistent snapshot and candidate items.
3. Enforce trust, sensitivity, age, retention and explicit policy constraints.
4. Select relevant facts, current turn, necessary history, tool dependencies and RAG evidence.
5. Apply model-specific token estimates, preserving reserved output budget.
6. Keep stable instructions and reusable prefix before dynamic user IDs/timestamps/retrieval where compatible with provider formatting.
7. Return an explainable inclusion/exclusion manifest and a stable assembly digest.
8. Instrument actual provider request/response, then reconcile provider-reported usage.

Do not silently discard pinned instructions or required tool-call pairs. On impossible budgets, return a typed budget error or an explicitly configured fallback. Summaries remain derived, lower-trust content.

## 6. Storage and synchronization ports

Ports: `ContextRepository`, `EventLedger`, `SnapshotRepository`, `SyncTransport`, `Tokenizer`, `PricingCatalog`, `TelemetrySink`, `PolicyEvaluator`, `ContentStore`. Ship in-memory adapter first, SQLite optional, PostgreSQL for shared mode. Shared service must implement authentication, authorization, optimistic concurrency (`expected_version`), idempotency keys, paginated queries, schema compatibility and bounded payload limits. Redis is optional cache/coordination, never the sole authoritative audit store.

## 7. Telemetry and audit reliability

The reference Rust Tokio design is a prototype, not a working exporter. Use bounded MPSC channels with explicit overflow strategy; batch/flush/shutdown; queue depth and dropped-event metrics; retry and circuit-breaker policies. Do not claim Tokio MPSC is universally lock-free or that crossing PyO3 has zero GIL overhead. Prefer per-instance lifecycle over a global immutable `OnceLock`. Durable audit events need a transactional outbox or append-only ledger; asynchronous OTLP alone is insufficient. Never export raw secrets or unrestricted prompt text by default. Propagate W3C trace context across services.

## 8. Proposed project structure

```text
context-engine/
├── DESIGN.md
├── Cargo.toml
├── crates/
│   ├── context-core/src/{lib,scope,item,version,snapshot,assembly,policy,lineage,token,usage,event,handoff}.rs
│   ├── context-telemetry/src/{lib,queue,worker,exporter}.rs
│   ├── context-storage/src/{lib,memory,sqlite}.rs
│   ├── context-sync/src/{lib,protocol,client}.rs
│   ├── context-python/src/lib.rs
│   └── context-node/src/lib.rs
├── services/context-server/src/{main,api,auth,repository}.rs
├── python/context_engine/{__init__,client,models}.py
├── python/context_engine/adapters/{langgraph,openai}.py
├── node/
├── schemas/{context,event,usage}/
├── tests/{unit,contract,integration,performance,security}/
├── examples/{python-local,python-shared,node-local}/
└── .github/workflows/
```

File layout is provisional and may change with implementation choices.

## 9. Illustrative Python SDK (not implemented)

```python
from context_engine import ContextEngine, ContextPolicy

engine = ContextEngine.local(policy=ContextPolicy(max_input_tokens=8000))
engine.ingest(session_id="s1", kind="user_message", content="Analyze this request")
assembly = engine.build(session_id="s1", model="provider-model")
print(assembly.manifest)
# Optional: ContextEngine.shared(endpoint=..., credentials=...)
```

## 10. Verification and acceptance gates

Unit: deterministic policy, immutability, budget, lineage, cost math, serialization. Property-based: no tenant leakage, idempotent replay, ordering, hash stability. Integration: SQLite/Postgres, authz, OTel Collector, disconnected service, duplicate/reordered events, exporter outage, partial streams. Cross-language: shared fixtures Rust/Python/Node. Observability: ingress-to-egress trace continuity and content redaction. Performance: p50/p95/p99 overhead, throughput, memory under queue saturation. Release: Python wheels and TestPyPI smoke tests; npm later. Establish numerical SLOs only after measurement.

## 11. Phased implementation plan

**Phase 0:** Agree domain entities, IDs, schema format, trust/tenant model, and acceptance fixtures. **Phase 1:** Rust core, in-memory store, Python bindings, local assembly, deterministic tests, TestPyPI. **Phase 2:** event ledger, bounded OTel, token/cost reconciliation. **Phase 3:** SQLite and shared service/Postgres, sync/conflict tests. **Phase 4:** LangGraph/provider adapters and Node SDK. **Phase 5:** production hardening, load/security testing, CI/CD.

## 12. Previous open decisions (resolved by ADR-002 and ADR-003)

1. Is a context item immutable and are corrections always represented as derived versions? **Recommendation: yes.**
2. Should context scopes be tenant + application + session + agent, with explicit sharing? **Recommendation: yes.**
3. Should authoritative audit and sampled telemetry be distinct? **Recommendation: yes.**
4. Should shared mode ship in the first PyPI alpha or after the embedded MVP? **Recommendation: after embedded MVP.**
5. Which end-to-end reference scenario should define acceptance: LangGraph agent handoff, RAG answer, or plain chat? **Recommendation: LangGraph agent handoff with RAG and tool output.**

**Implementation is intentionally deferred pending domain contract approval.**


---

# Part II — Detailed Domain Contract Specification (v0.3)

**Status:** Design only. Rust definitions below are normative sketches; compilation and SDK compatibility are not yet verified.

## 13. Approved architectural decisions

- **ADR-002: Immutable source context.** A `ContextItem` and each `ContextVersion` are immutable. A correction produces a new version and atomically advances a `ContextHead` pointer with expected-version compare-and-swap. Old versions remain accessible subject to retention and deletion requirements.
- **ADR-003: Explicit handoff authorization.** No agent implicitly inherits another agent's context. Handoffs require an authenticated actor, target scope, exact item/version allowlist, purpose, authorization decision, expiry, and one-time consumption semantics where configured. Server independently checks authorization.
- **ADR-004: Audit vs telemetry.** Domain/audit records are durable and cannot rely solely on a best-effort OpenTelemetry queue. OTLP export is asynchronous and may be lossy; operational event persistence follows the storage transaction/outbox contract.
- **ADR-005: Source/selection separation.** `ContextItem` is source data; `ContextAssembly` is a model-specific, immutable selection. Pruning does not erase source history or rewrite source item hashes.

## 14. Identity, serialization and trust boundaries

Canonical wire format: schema-versioned JSON for public contracts; canonical deterministic byte encoding for hashes with explicit field order, Unicode handling and versioned hash algorithm. IDs are opaque typed strings (UUIDv7/ULID candidate, decision deferred); timestamps are UTC epoch milliseconds; `trace_id` is 16-byte W3C-compatible hex, `span_id` is 8-byte hex. Never use `f64` for financial ledger amounts: store integer micros of USD (or decimal strings for other currencies). Token counts are unsigned 64-bit; integer overflow is an error. Hashes are integrity evidence, not authentication or authorization; consider keyed hashes where content is guessable. No raw sensitive context in telemetry by default.

```rust
// crates/context-core/src/domain/ids.rs — design sketch
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct ContextItemId(pub String);
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct ContextVersionId(pub String);
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct AgentId(pub String);
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct TenantId(pub String);
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct AssemblyId(pub String);
```

All IDs validated for length and syntax at construction; avoid exposing unchecked tuple constructors in final implementation.

## 15. Detailed domain structs

### 15.1 ContextScope and Actor

```rust
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ContextScope {
    pub tenant_id: TenantId,
    pub application_id: String,
    pub session_id: String,
    pub agent_id: Option<AgentId>,
    pub namespace: String,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Actor {
    pub principal_id: String,
    pub principal_kind: PrincipalKind, // User | Agent | Service
    pub authenticated_tenant: TenantId,
}
```

**Invariants:** tenant ID mandatory; cross-tenant reads/writes denied by default; agent scope is narrower than session scope; actor identity is established by the trusted boundary, not self-reported in payload; service validates every access even if SDK already checked.

### 15.2 ContextItem, ContentRef, Provenance

```rust
#[derive(Clone, Debug, Serialize, Deserialize)]
pub enum ContentRef {
    InlineText { text: String },
    InlineJson { canonical_json: String },
    Blob { uri: String, media_type: String, sha256: String, size_bytes: u64 },
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub enum ContextKind {
    SystemInstruction, UserMessage, AssistantMessage,
    ToolCall, ToolResult, RetrievedChunk, Document,
    ExtractedFact, Summary, AgentOutput, Other(String),
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Provenance {
    pub source_system: String,
    pub source_id: String,
    pub parent_versions: Vec<ContextVersionId>,
    pub producing_event_id: Option<String>,
    pub created_at_ms: i64,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ContextItem {
    pub id: ContextItemId,
    pub scope: ContextScope,
    pub kind: ContextKind,
    pub content: ContentRef,
    pub provenance: Provenance,
    pub classification: DataClassification,
    pub content_sha256: String,
    pub schema_version: u16,
}
```

**Invariants:** item ID unique within its tenant; content hash computed over canonical content bytes; blob references require immutable blob version and verified digest; classification cannot be silently downgraded; `parent_versions` must exist and be accessible at creation; arbitrary content must be size-limited. `ContentRef` intentionally does not place large binaries inside OTLP events. Content types may later add images/audio/video with structured parts and modality-specific token accounting.

### 15.3 ContextVersion and ContextHead

```rust
#[derive(Clone, Debug, Serialize, Deserialize)]
pub enum RevisionReason { Correction, Redaction, Enrichment, Reclassification }
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ContextVersion {
    pub version_id: ContextVersionId,
    pub item_id: ContextItemId,
    pub revision: u64,
    pub previous_version_id: Option<ContextVersionId>,
    pub replacement_item_id: ContextItemId,
    pub reason: RevisionReason,
    pub actor_id: String,
    pub committed_at_ms: i64,
    pub version_hash: String,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ContextHead {
    pub logical_item_id: ContextItemId,
    pub current_version_id: ContextVersionId,
    pub generation: u64,
}
```

**Invariants:** revision starts at 1 and increases by exactly one; prior version immutable; each version references a distinct immutable replacement item for corrections; no cycles; head update requires `expected_generation`; reject concurrent stale writes; reads can pin a version for reproducibility. The initial version is created at first commit. Note that retention/erasure may remove payload bytes while retaining minimal non-sensitive tombstones and audit metadata where legally permissible.

### 15.4 PolicyDecision and ContextAssembly

```rust
#[derive(Clone, Debug, Serialize, Deserialize)]
pub enum DecisionOutcome { Allow, Deny, Redact, Defer }
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PolicyDecision {
    pub decision_id: String,
    pub policy_id: String,
    pub policy_version: String,
    pub actor_id: String,
    pub item_version_id: ContextVersionId,
    pub outcome: DecisionOutcome,
    pub reason_code: String,
    pub evaluated_at_ms: i64,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AssemblyEntry {
    pub item_version_id: ContextVersionId,
    pub decision_id: String,
    pub position: u32,
    pub rendered_hash: String,
    pub estimated_tokens: u64,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ContextAssembly {
    pub assembly_id: AssemblyId,
    pub scope: ContextScope,
    pub model_id: String,
    pub tokenizer_id: String,
    pub budget_tokens: u64,
    pub entries: Vec<AssemblyEntry>,
    pub total_estimated_tokens: u64,
    pub prompt_hash: String,
    pub created_at_ms: i64,
}
```

**Invariants:** no denied/deferred item appears in assembly; redacted items use the approved redacted representation and its rendered hash; entries are ordered, unique by position; budget accounts for model message framing, tools, multimodal payload and reserved output allowance; if hard budget cannot be satisfied, fail explicitly. Keep exact rendered prompt metadata for reproducibility without logging raw prompt by default. Preserve stable prefixes when possible for cache efficiency; timestamps/dynamic metadata should not be inserted ahead of stable content unless necessary.

### 15.5 AgentHandoff and authorization

```rust
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AgentHandoff {
    pub handoff_id: String,
    pub from_scope: ContextScope,
    pub to_scope: ContextScope,
    pub authorized_versions: Vec<ContextVersionId>,
    pub purpose: String,
    pub authorization_decision_id: String,
    pub issued_by: String,
    pub expires_at_ms: i64,
    pub max_consumptions: u32,
    pub created_at_ms: i64,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum HandoffStatus { Requested, Authorized, Rejected, Revoked, Expired, Consumed }
```

**Invariants:** default deny; source and destination agent identities explicit; target can access only allowlisted pinned versions; tenant crossing requires separate explicit delegation policy, initially unsupported; expiry checked at consumption; revocation enforced at the authoritative access boundary; atomic consume prevents replay beyond limit; receiving agent cannot expand scope via metadata edits; denial is audited without exposing restricted content.

### 15.6 ContextEvent, UsageRecord, CostEntry, Snapshot

```rust
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ContextEvent {
    pub event_id: String,
    pub event_type: String,
    pub schema_version: u16,
    pub tenant_id: TenantId,
    pub trace_id: String,
    pub span_id: String,
    pub causation_event_id: Option<String>,
    pub correlation_id: String,
    pub actor_id: String,
    pub subject_version_ids: Vec<ContextVersionId>,
    pub occurred_at_ms: i64,
    pub sequence: u64,
    pub metadata: std::collections::BTreeMap<String, String>,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct UsageRecord {
    pub usage_id: String,
    pub provider: String,
    pub model: String,
    pub request_id: String,
    pub input_tokens_estimated: u64,
    pub input_tokens_reported: Option<u64>,
    pub output_tokens_reported: Option<u64>,
    pub cached_input_tokens_reported: Option<u64>,
    pub pricing_version: String,
    pub status: UsageStatus, // Estimated | Reported | Reconciled
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CostEntry {
    pub entry_id: String,
    pub usage_id: String,
    pub amount_usd_micros: i64,
    pub category: String,
    pub pricing_version: String,
    pub is_estimate: bool,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ContextSnapshot {
    pub snapshot_id: String,
    pub scope: ContextScope,
    pub pinned_versions: Vec<ContextVersionId>,
    pub sequence_watermark: u64,
    pub snapshot_hash: String,
}
```

**Invariants:** event ID/idempotency key unique within tenant; event sequence monotonic per aggregate (not globally across processes); usage record unique by provider request ID within scope; repeated provider callbacks are idempotent; negative costs allowed only as explicit adjustments/refunds; reconcile rather than overwrite original estimate; pricing effective-date and model tier explicit. Snapshot pins exact versions and sequence watermark. Event data redacted/allowlisted by default. Trace/span correlation is not a substitute for transactional event ordering.

## 16. Lifecycle transition specifications

| Aggregate | Valid transitions | Invalid examples |
|---|---|---|
| Ingestion | Received → Validated → Committed; Received/Validated → Rejected | Rejected → Committed without new ingestion attempt |
| Version | Proposed → Committed; Proposed → Conflict/Rejected | Mutating committed version; stale head generation |
| Assembly | Draft → Evaluated → Finalized; Draft/Evaluated → Failed | Editing finalized assembly; sending denied item |
| Handoff | Requested → Authorized/Rejected; Authorized → Consumed/Revoked/Expired | Rejected → Consumed; Expired → Authorized |
| Usage | Estimated → Reported → Reconciled | Duplicating a cost charge on callback retry |
| Export | Queued → Exported/RetryPending/Dropped | Reporting exported when exporter only accepted enqueue |

`Consumed` should represent completed allowed consumption; if multiple uses are allowed, record consumption count separately and transition to Consumed only at limit. An authorized handoff can be revoked or expire before limit.

**Transactional rules:** Commit item+version+head+audit event in one transaction where supported; in remote mode use transactional outbox to publish after commit. A failed audit persistence must fail closed for operations requiring mandatory audit. OTLP export failures must not erase durable audit records. Explicit flush and shutdown with bounded timeouts.

## 17. Domain errors and API mapping

```rust
#[derive(Debug, thiserror::Error)]
pub enum ContextError {
    #[error("invalid domain input: {code}")]
    Validation { code: String },
    #[error("context item or version not found")]
    NotFound,
    #[error("access denied")]
    AccessDenied,
    #[error("scope mismatch")]
    ScopeMismatch,
    #[error("version conflict: expected {expected}, actual {actual}")]
    VersionConflict { expected: u64, actual: u64 },
    #[error("context token budget exceeded")]
    BudgetExceeded,
    #[error("handoff expired or revoked")]
    HandoffUnavailable,
    #[error("unsupported tokenizer or model")]
    UnsupportedTokenizer,
    #[error("storage unavailable")]
    StorageUnavailable,
    #[error("audit persistence unavailable")]
    AuditUnavailable,
    #[error("telemetry queue full")]
    TelemetryBackpressure,
    #[error("unsupported schema version")]
    UnsupportedSchemaVersion,
    #[error("idempotency key reused with different payload")]
    IdempotencyConflict,
}
```

Python bindings map to typed `ContextEngineError` subclasses; TypeScript maps to error classes with stable machine-readable codes. Shared service mapping: validation 400/422, access 403 (or 404 to prevent enumeration), missing 404, conflict 409, budget 422, transient storage/audit 503. Never expose secret identifiers or payload contents in exception messages.

## 18. Required unit-test specification (test-first)

| Test ID | Component | Given / action | Expected assertion |
|---|---|---|---|
| SCOPE-001 | Scope | Agent A requests Agent B private item | AccessDenied and denial audit event |
| SCOPE-002 | Scope | Same item ID in different tenants | No cross-tenant resolution |
| ITEM-001 | Item | Ingest text and compute hash twice | Deterministic digest |
| ITEM-002 | Item | Mutate source payload after commit | Stored committed value/hash unchanged |
| ITEM-003 | Item | Blob digest mismatch | Validation error; no commit |
| VER-001 | Version | Correct existing item | New immutable version, old remains retrievable |
| VER-002 | Version | Concurrent updates with same generation | Exactly one wins; other VersionConflict |
| VER-003 | Version | Revision graph contains cycle | Reject graph |
| ASM-001 | Assembly | Policy denies a frame | Excluded; reason recorded |
| ASM-002 | Assembly | Pinned system + recent frames exceed budget | BudgetExceeded, never silent overflow |
| ASM-003 | Assembly | Stable prefix, changing dynamic metadata | Detect changed prompt hash and measure cache impact |
| ASM-004 | Assembly | Render same pinned versions twice | Identical deterministic assembly hash |
| HAND-001 | Handoff | No authorization decision | Reject before data access |
| HAND-002 | Handoff | Expired grant | Deny consumption |
| HAND-003 | Handoff | Two concurrent one-use consumers | Exactly one succeeds |
| HAND-004 | Handoff | Unauthorized extra version appended | Denied; immutable grant unchanged |
| EVT-001 | Event | Duplicate idempotency key, same payload | One durable event |
| EVT-002 | Event | Duplicate key, different payload | IdempotencyConflict |
| EVT-003 | Event | OTLP queue saturated | Defined drop/backpressure behavior and loss counter |
| EVT-004 | Event | Audit persistence fails | Mandatory-audit operation fails closed |
| COST-001 | Cost | Provider callback repeated | Exactly one billable usage entry |
| COST-002 | Cost | Estimated vs reported tokens differ | Both retained, reconciliation adjustment explicit |
| COST-003 | Cost | High token counts | No integer overflow or float money rounding |
| SNAP-001 | Snapshot | Later corrections committed | Historical snapshot resolves old pinned versions |
| SYNC-001 | Sync | Offline retry with same idempotency key | No duplicate remote commit |
| SECURITY-001 | Security | Secret in source content | No raw secret in default telemetry export |
| BIND-001 | Python/Node | Same canonical fixture through both SDKs | Equivalent hashes and policy results |

**Testing layers:** Rust `cargo test` domain and property-based tests (`proptest`); adapter contract tests with in-memory/SQLite/Postgres implementations; concurrency tests for CAS and handoff; Python `pytest` and Node integration tests; OTel collector end-to-end tests; failure injection for exporter/storage/network; cross-language golden fixtures; benchmarks (p50/p95/p99 latency, allocation, throughput, event drop rate). Test boundaries must assert trace IDs, span IDs, reason codes, version lineage and usage accounting, not only success responses.

## 19. Proposed file ownership and build order

```text
crates/context-core/src/
  domain/{ids,scope,item,version,assembly,policy,handoff,event,usage,snapshot,error}.rs
  application/{ingest,correct,assemble,authorize_handoff,consume_handoff,reconcile_usage}.rs
  ports/{repository,policy,tokenizer,clock,id_generator,event_store,blob_store}.rs
  telemetry/{event_bus,otel_exporter}.rs
  lib.rs
crates/context-python/src/lib.rs
crates/context-node/src/lib.rs
crates/context-service/src/{api,auth,storage}.rs
python/context_engine/{__init__,models,errors,integrations}.py
sdk/node/src/index.ts
tests/{fixtures,contract,integration,security,benchmarks}/
```

Implementation order (approval required at each gate): (1) typed IDs, Scope and Error; (2) immutable Item and Version plus repository contracts; (3) policy and assembly; (4) handoff; (5) durable audit/events; (6) token/cost ledger; (7) Python SDK; (8) optional shared service; (9) Node SDK and publishing. This order avoids premature native binding and telemetry optimization before domain invariants are tested.

## 20. Open design questions before code

1. Should v0.1 use **in-memory only** or also ship a **SQLite adapter**? Recommendation: in-memory first, SQLite as next milestone.
2. Should `ContextItem` be a **logical identity with separate immutable revisions**, or should each revision have a **new physical item ID**? Current sketch uses a stable logical ID (`ContextHead.logical_item_id`) plus distinct immutable replacement item IDs; confirm before implementation.
3. What is the mandatory audit guarantee in local mode: **fail closed when durable audit is configured**, with explicitly documented best-effort mode for experimentation? Recommendation: yes.
4. Which tokenizer adapters are needed first? Recommendation: configurable interface, OpenAI-compatible tokenizer initially, exact provider usage for billing; no claim of universal token precision.
5. How will erasure requirements interact with append-only provenance? Recommendation: encrypt content separately, support payload deletion/crypto-shredding, and retain only permitted minimal metadata.

**Implementation status:** No Rust source has been created or compiled in this design revision.

---

# Part III — Repository and Transaction Contract (v0.4)

**Status:** Design only; no Rust implementation or migrations executed.
**ADR-006 approved:** Stable logical `ContextItemId` with independent immutable `ContextVersionId` records; `ContextHead` is the only mutable version pointer.

## 22. Aggregate boundaries and ownership

- `ContextItemIdentity`: logical ID, tenant/scope, kind, creation metadata. Its identity and tenant never change.
- `ContextVersion`: immutable version ID, logical item ID, monotonic `revision`, parent version ID, content reference, digest, provenance, actor, correction reason, created timestamp, schema version. Versions are never updated; retention/legal deletion is a separate privileged workflow.
- `ContextHead`: `(tenant_id, item_id) -> (version_id, revision)`, updated only with optimistic concurrency. Head is a projection, not historical evidence.
- `AuditEvent` and `OutboxRecord`: append-only and committed atomically with version/head changes.
- `IdempotencyRecord`: scoped to tenant + operation + caller key; stores request digest and committed result. Same key with different request digest is rejected.
- `ContextAssembly` references **exact version IDs**, never just logical IDs. Snapshots pin versions to avoid read skew.

**Naming reconciliation with v0.3:** `ContextItem` means stable logical identity in repository APIs. Content is held in immutable `ContextVersion` records. If an API exposes a fully materialized `ContextItem`, it is a read-only projection of identity + a particular version, not an independently mutable source object.

## 23. Repository ports — Rust interface sketches

These sketches express contracts, not compiling production code. Rust async trait object-safety, transaction lifetimes and backend-specific error conversions will be settled during implementation.

```rust
pub struct ExpectedHead {
    pub item_id: ContextItemId,
    pub expected_version_id: ContextVersionId,
    pub expected_revision: u64,
}

pub struct CorrectionCommand {
    pub tenant_id: TenantId,
    pub item_id: ContextItemId,
    pub expected: ExpectedHead,
    pub new_version_id: ContextVersionId,
    pub new_content: ContentRef,
    pub reason: String,
    pub actor: Actor,
    pub idempotency_key: String,
    pub request_digest: String,
}

pub struct CommitReceipt {
    pub item_id: ContextItemId,
    pub version_id: ContextVersionId,
    pub revision: u64,
    pub event_id: String,
    pub transaction_id: String,
}

pub trait ContextReadRepository: Send + Sync {
    async fn get_identity(&self, scope: &ContextScope, id: &ContextItemId)
        -> Result<Option<ContextItemIdentity>, RepositoryError>;
    async fn get_head(&self, scope: &ContextScope, id: &ContextItemId)
        -> Result<Option<ContextHead>, RepositoryError>;
    async fn get_version(&self, scope: &ContextScope, id: &ContextVersionId)
        -> Result<Option<ContextVersion>, RepositoryError>;
    async fn list_versions(&self, scope: &ContextScope, id: &ContextItemId,
        cursor: Option<String>, limit: u32)
        -> Result<VersionPage, RepositoryError>;
}

pub trait ContextWriteRepository: Send + Sync {
    async fn create_item(&self, cmd: CreateItemCommand)
        -> Result<CommitReceipt, RepositoryError>;
    async fn correct_item(&self, cmd: CorrectionCommand)
        -> Result<CommitReceipt, RepositoryError>;
}

pub trait SnapshotRepository: Send + Sync {
    async fn create_consistent_snapshot(&self, query: SnapshotQuery)
        -> Result<ContextSnapshot, RepositoryError>;
}

pub trait AuditRepository: Send + Sync {
    async fn get_events(&self, scope: &ContextScope, item: &ContextItemId,
        cursor: Option<String>) -> Result<EventPage, RepositoryError>;
}
```

**Unit of work:** The application service uses a `TransactionManager::execute(...)` abstraction. Within a single transaction, repository operations share the same transaction handle; the interface must not allow a caller to commit only a head update while omitting the immutable version or outbox. A dedicated `correct_item` atomic command is the preferred public API. Separate low-level ports are private to storage adapters.

## 24. Transaction protocol — correction

1. Authenticate actor and resolve tenant from trusted credentials; reject unauthorized scope.
2. Validate command, content type/size, correction reason, expected head and request digest.
3. Begin database transaction; acquire or check idempotency record **inside the transaction**.
4. If idempotency key exists with same digest, return stored receipt; with different digest, fail.
5. Read current head and compare both expected version and revision.
6. Insert immutable `ContextVersion` with revision `expected_revision + 1`, exact parent version, canonical digest and provenance.
7. Compare-and-swap `ContextHead` using tenant, item ID, expected revision and expected version; require exactly one affected row.
8. Insert immutable audit event and durable outbox record; store idempotency receipt.
9. Commit. Only after commit can asynchronous publisher deliver outbox events; consumers deduplicate by event ID.
10. On conflict or any failure, roll back **all** writes. Retrying a conflict requires rereading the head and deliberate correction/rebase; do not blindly retry with stale assumptions.

**PostgreSQL SQL sketch:**

```sql
BEGIN;
-- Idempotency claim/check must be serialized by a unique constraint.
INSERT INTO context_versions (
    tenant_id, version_id, item_id, revision, parent_version_id,
    content_digest, content_ref, actor_id, correction_reason, created_at
) VALUES (
    :tenant, :new_version, :item, :expected_revision + 1,
    :expected_version, :digest, :content_ref, :actor, :reason, NOW()
);
UPDATE context_heads
SET version_id = :new_version, revision = revision + 1
WHERE tenant_id = :tenant AND item_id = :item
  AND version_id = :expected_version AND revision = :expected_revision;
-- Assert row_count = 1, else ROLLBACK and VersionConflict.
INSERT INTO audit_events (...) VALUES (...);
INSERT INTO outbox_events (...) VALUES (...);
INSERT INTO idempotency_results (...) VALUES (...);
COMMIT;
```

Enforce FK `(tenant_id,item_id)` to identities, unique `(tenant_id,item_id,revision)`, unique `(tenant_id,version_id)`, unique `(tenant_id,operation,idempotency_key)`, and tenant-scoped FK for head-to-version. Use DB constraints as defense in depth. If the version insert conflicts before the head CAS, normalize that specific uniqueness error to `VersionConflict` where appropriate.

**External blob storage caveat:** Blob uploads cannot join the SQL transaction. Stage content by digest before commit, make references visible only after successful commit, and garbage-collect orphaned staged blobs. Do not promise atomic cross-system commits.

## 25. Consistent reads, snapshots and synchronization

- Snapshot creation reads heads and versions within one repeatable-read transaction (or an equivalent consistent view) and records exact version IDs and manifest digest.
- A multi-item snapshot must not resolve each head in independent transactions and call that a consistent snapshot.
- Local in-memory adapter uses one atomic lock/transaction boundary; SQLite uses a write transaction; PostgreSQL is authoritative in shared mode.
- Offline local writes receive a provisional synchronization status. Shared service performs authoritative validation/CAS on sync; conflicts remain explicit, not last-write-wins.
- The shared service rechecks handoff authorization and version visibility at acceptance and consumption; grants can expire or be revoked. A grant does not make underlying sensitive data universally readable.

## 26. Lifecycle state machines

**Logical item:** `ACTIVE -> ARCHIVED -> RETENTION_PENDING -> PURGED` (purge privileged and policy-driven; audit metadata retention subject to law). `ARCHIVED -> ACTIVE` only if policy permits. Correcting an active item creates a version; it is not a lifecycle state transition.

**Version:** `STAGED -> COMMITTED`; `STAGED -> ABORTED`; committed records never return to staged and cannot be edited. Physical erasure is governed separately by deletion policy.

**Outbox:** `PENDING -> LEASED -> DELIVERED`; `LEASED -> PENDING` on retry/lease expiry; `LEASED -> DEAD_LETTER` after policy-defined failures; operators may explicitly requeue. Delivery is at-least-once, not exactly-once.

**Agent handoff:** `REQUESTED -> AUTHORIZED -> ACCEPTED -> CONSUMED`; rejection from `REQUESTED` or `AUTHORIZED`; expiry from `AUTHORIZED` or `ACCEPTED`; revoked before consumption. `CONSUMED`, `REJECTED`, `EXPIRED`, `REVOKED` terminal. Authorization is required for each permitted transition.

## 27. Error taxonomy

```rust
pub enum DomainError {
    InvalidIdentifier,
    InvalidScope,
    InvalidContent,
    InvalidTransition { from: String, to: String },
    BudgetExceeded,
    LineageInvalid,
}

pub enum RepositoryError {
    NotFound,
    VersionConflict { expected_revision: u64, actual_revision: Option<u64> },
    IdempotencyKeyReuse,
    DuplicateVersion,
    ConstraintViolation,
    SerializationFailure,
    StorageUnavailable,
    TransactionAborted,
    CorruptRecord,
}

pub enum AccessError {
    Unauthenticated,
    Forbidden,
    HandoffNotAuthorized,
    GrantExpired,
    GrantRevoked,
    TenantMismatch,
}

pub enum SyncError {
    RemoteUnavailable,
    RemoteVersionConflict,
    SchemaIncompatible,
    RetryExhausted,
}
```

Do not expose record existence across tenant boundaries; outward-facing APIs may map unauthorized reads to `NotFound`. Internal structured diagnostics retain a safe reason code. Never put sensitive content in error messages.

## 28. Test-first specifications

| ID | Level | Scenario | Expected result |
|---|---|---|---|
| R01 | Unit | Create identity and v1 | head revision 1; one version; one audit/outbox |
| R02 | Unit | Correct v1 -> v2 | head v2; v1 unchanged; parent v1 |
| R03 | Unit | Correction without reason | validation failure; no writes |
| R04 | Unit | Stale expected revision | `VersionConflict`; zero partial writes |
| R05 | Concurrency | Two corrections race from v1 | exactly one succeeds; one conflicts |
| R06 | Unit | Same idempotency key and payload | same receipt; no duplicate version/event |
| R07 | Unit | Same key different payload | `IdempotencyKeyReuse` |
| R08 | Unit | Crash before commit | rollback version, head, event, idempotency |
| R09 | Integration | Crash after commit before publish | outbox replays; no lost audit event |
| R10 | Integration | Duplicate outbox delivery | consumer processes once by event ID |
| R11 | Security | Cross-tenant read or correction | denied; no data disclosure |
| R12 | Security | Unauthorized handoff | no target context exposure |
| R13 | Security | Revoked handoff grant | consumption fails |
| R14 | Integration | Multi-item snapshot during corrections | coherent point-in-time version manifest |
| R15 | Unit | Assembly uses pinned versions | historical assembly unaffected by head update |
| R16 | Property | Revision monotonicity | no gaps for committed linear correction sequence |
| R17 | Property | Content canonicalization | same canonical content -> same digest |
| R18 | Property | Failed correction | all-or-nothing state invariants |
| R19 | Integration | Offline local write then remote conflict | explicit sync conflict, no silent overwrite |
| R20 | Integration | PostgreSQL unique/FK constraints | invalid cross-item/version refs rejected |
| R21 | Integration | Staged blob then rollback | blob never referenced as committed; eligible for cleanup |
| R22 | Contract | Rust/Python/Node fixtures | same IDs, digests, errors and version semantics |
| R23 | Performance | Parallel updates and reads | latency/throughput measured, no correctness regression |
| R24 | Security | Untrusted actor-supplied tenant | ignored/rejected against authenticated tenant |
| R25 | Unit | Invalid state transition | typed `InvalidTransition` |
| R26 | Integration | Retry after uncertain commit | idempotency receipt resolves outcome |
| R27 | Integration | Outbox delivery failures | bounded retries, dead letter, observable backlog |

**Test infrastructure:** Rust `cargo test` for pure domain; property-based tests via `proptest`; in-memory adapter contract suite; PostgreSQL integration tests in isolated disposable DB; fault injection around each write and commit boundary; parallel test harness for CAS races. Python/Node bindings tested only after core contracts pass.

**Acceptance gate:** All R01–R27 pass where applicable to the release phase; no partial commits, no cross-tenant reads, deterministic fixture parity, and documented recovery from exporter outages. Record p50/p95/p99 and contention results before choosing numerical SLOs.

## 29. Suggested module layout (design only)

```text
crates/context-core/src/
  domain/{ids,scope,item,version,head,assembly,handoff,event,error}.rs
  application/{commands,correction_service,snapshot_service}.rs
  ports/{context_read,context_write,snapshot,audit,transaction}.rs
crates/context-storage/src/
  memory/{mod,transaction}.rs
  postgres/{mod,context_repo,transaction,migrations}.rs
  sqlite/{mod,transaction}.rs
crates/context-sync/src/{client,conflict,protocol}.rs
crates/context-telemetry/src/{outbox_worker,otel_exporter}.rs
services/context-server/src/{api,auth,application}.rs
```

## 30. Design decisions to review before implementation

1. **ID format:** UUIDv7 or ULID, with strict opaque typed wrappers; choose one before fixtures.
2. **Revision start:** Proposed `1` for the initial version; consistent across storage adapters.
3. **Correction shape:** Strictly linear single-parent revisions for a logical item; derived summaries/merges create new logical items with multi-source lineage.
4. **Read consistency:** PostgreSQL repeatable-read snapshots; local adapters must offer equivalent manifest semantics.
5. **MVP storage:** In-memory first, PostgreSQL adapter when shared service is introduced; SQLite optional.
6. **Privacy retention:** Define purge semantics for blobs, derived versions, indexes and audit metadata before production deployment.

**No implementation, migrations, or package publishing has been performed.**

---

# Context Engine v0.5 — Approved IDs, Rust APIs, dependency graph, TDD plan

**Status:** Design only; no implementation authorized. **Supersedes** open choices in v0.4. **Date:** 2026-10-26.

## 31. ADR-004 — Decisions confirmed

| Decision | Approved behavior | Consequence |
|---|---|---|
| Identity | UUIDv7 for item, version, operation, event, handoff and assembly identifiers | IDs are sortable approximately by creation time, but are **not** a reliable total order; use revision numbers and committed sequence for correctness |
| Revisions | Single linear history per logical item | One current head; correction requires an expected revision; no branch/merge inside one item |
| First adapter | In-memory transactional repository | No PostgreSQL, SQLite, Redis or network dependency for v0.1; process restart loses state |
| Handoffs | Explicit policy-authorized transfer | Destination access is never inferred from shared session |
| Context data | Immutable versions with stable item ID | Logical item is a stable identity; payload belongs to version, not a mutable `ContextItem` row |

**Clarification of earlier schema:** `ContextItem` should be an immutable *logical identity descriptor* (item_id, initial scope, kind, creation metadata). `ContextVersion` contains immutable content parts, content digest, provenance, classification and previous version reference. A correction never mutates the original content. `ContextHead` is the sole mutable pointer. The earlier v0.3 shorthand putting content directly on `ContextItem` is superseded by this rule.

**Explicit exclusions for v0.1:** Distributed consensus, automatic CRDT merge, full shared service, PostgreSQL adapter, multi-language bindings, LLM summarization, and automatic framework instrumentation. Interfaces may anticipate these without implementing them.

## 32. Rust workspace and dependency direction

```text
context-engine/
  Cargo.toml                      # workspace; no application logic
  crates/
    context-domain/              # value objects, aggregates, errors, invariants
      src/{lib,ids,scope,content,item,version,head,events,policy,handoff,usage,errors}.rs
    context-application/         # use cases, repository ports, transaction contracts
      src/{lib,commands,queries,services,ports,unit_of_work}.rs
    context-memory/              # in-memory adapter with atomic commit
      src/{lib,state,repository,transaction}.rs
    context-telemetry/           # bounded async queue and optional OTel exporter (later milestone)
      src/{lib,bus,events,export}.rs
    context-python/              # PyO3 adapter and Python packaging (later milestone)
      src/lib.rs
  python/context_engine/         # ergonomic Python API and typing
  tests/                          # cross-crate integration and concurrency tests
  docs/adr/                       # architectural decisions
```

**Allowed dependency graph:** `domain` has no dependency on other workspace crates; `application -> domain`; `memory -> application + domain`; `telemetry -> domain` (or stable event DTO crate if required); `python -> application + memory + domain`. `domain` must not import PyO3, Tokio, SQLx, OpenTelemetry, LangChain or provider SDKs. Avoid cyclic dependencies and framework-specific types in public ports.

**Proposed external crates (versions to be pinned and verified at implementation):** `uuid` (v7/serde), `serde`, `serde_json`, `thiserror`, `sha2`, `time` (UTC timestamps), `rust_decimal` (money), `parking_lot` or std locks for in-memory atomicity, `proptest` for invariants. `tokio`, `tracing`, `opentelemetry` and `pyo3` are isolated to their adapters. Avoid adding all optional dependencies to the domain crate.

## 33. Public domain API contracts (design signatures, not implementation)

```rust
// context-domain/src/ids.rs
pub struct ContextItemId(Uuid);   // UUIDv7; typed newtype
pub struct ContextVersionId(Uuid);
pub struct ContextEventId(Uuid);
pub struct OperationId(Uuid);
pub struct HandoffId(Uuid);
pub struct ContextAssemblyId(Uuid);

// context-domain/src/item.rs
pub struct ContextItem {
    pub id: ContextItemId,
    pub scope: ContextScope,
    pub kind: ContextKind,
    pub created_at: OffsetDateTime,
}

// context-domain/src/version.rs
pub struct ContextVersion {
    pub id: ContextVersionId,
    pub item_id: ContextItemId,
    pub revision: u64,                 // starts at 1; contiguous per item
    pub predecessor_id: Option<ContextVersionId>,
    pub parts: Vec<ContentPart>,      // immutable, validated, size-limited
    pub provenance: Provenance,
    pub content_digest: ContentDigest,
    pub created_at: OffsetDateTime,
    pub actor: ActorId,
    pub operation: VersionOperation,
}

pub struct ContextHead {
    pub item_id: ContextItemId,
    pub version_id: ContextVersionId,
    pub revision: u64,
}

// context-domain/src/handoff.rs
pub struct AgentHandoffRequest {
    pub id: HandoffId,
    pub from: AgentId,
    pub to: AgentId,
    pub requested_refs: Vec<VersionRef>,
    pub scope: ContextScope,
    pub idempotency_key: String,
}

pub struct HandoffAuthorization {
    pub request_id: HandoffId,
    pub permitted_refs: Vec<VersionRef>,
    pub decision_ids: Vec<PolicyDecisionId>,
    pub policy_version: String,
    pub expires_at: OffsetDateTime,
}
```

**API rules:** Constructors are checked (`try_new`), IDs have no unchecked public constructors, and internal fields requiring invariants are private with getters. DTOs can be serialized with schema versions; serde deserialization must not bypass validation. Content digests are computed from versioned canonical serialization, including content type and ordering. Canonicalization rules must be specified and tested before cross-language parity claims. No token count from whitespace splitting is accepted as a provider-accurate value.

## 34. Application ports and use-case contracts

```rust
pub trait ContextReadRepository {
    fn get_item(&self, id: ContextItemId) -> Result<Option<ContextItem>, RepoError>;
    fn get_head(&self, id: ContextItemId) -> Result<Option<ContextHead>, RepoError>;
    fn get_version(&self, id: ContextVersionId) -> Result<Option<ContextVersion>, RepoError>;
    fn list_versions(&self, id: ContextItemId) -> Result<Vec<ContextVersion>, RepoError>;
}

pub trait ContextTransaction {
    fn insert_item(&mut self, item: ContextItem) -> Result<(), RepoError>;
    fn insert_version(&mut self, version: ContextVersion) -> Result<(), RepoError>;
    fn compare_and_swap_head(&mut self, item: ContextItemId,
        expected_revision: Option<u64>, new_head: ContextHead) -> Result<(), RepoError>;
    fn append_audit_event(&mut self, event: ContextEvent) -> Result<(), RepoError>;
    fn reserve_idempotency_key(&mut self, key: &str, request_digest: ContentDigest)
        -> Result<IdempotencyOutcome, RepoError>;
    fn commit(self: Box<Self>) -> Result<CommitReceipt, RepoError>;
    fn rollback(self: Box<Self>);
}

pub trait UnitOfWork {
    fn begin(&self) -> Result<Box<dyn ContextTransaction + '_>, RepoError>;
}

pub trait AuthorizationPort {
    fn authorize_read(&self, actor: &Actor, scope: &ContextScope,
        refs: &[VersionRef]) -> Result<AuthorizationDecision, DomainError>;
    fn authorize_handoff(&self, request: &AgentHandoffRequest)
        -> Result<HandoffAuthorization, DomainError>;
}

pub trait Clock { fn now(&self) -> OffsetDateTime; }
pub trait IdGenerator { fn next_uuid_v7(&self) -> Uuid; }
pub trait DigestProvider { fn digest(&self, canonical_bytes: &[u8]) -> ContentDigest; }
```

**Port semantics:** `commit` is all-or-nothing, including audit event and idempotency reservation. A failed CAS must leave no visible version/event. `reserve_idempotency_key` distinguishes same-key/same-request replay from same-key/different-request conflict. Read methods return copies/immutable values, never writable references to store internals. No storage lock is held while invoking user callbacks or external authorization/telemetry services. For a future SQL adapter, transactions are DB-backed; the in-memory adapter must emulate the same externally observable contract.

**Use cases (application services):** `CreateContextItem`, `CorrectContextItem`, `ReadContextVersion`, `GetCurrentContext`, `RequestAgentHandoff`, `AcceptAgentHandoff`, `AssembleContext` (later milestone). Each accepts typed commands with `actor`, `scope`, `operation_id`, and idempotency key where applicable; returns typed results including committed version IDs and audit correlation IDs. All reads require an authorization decision, not merely writes.

## 35. Transaction protocol and concurrency model

**Create:** validate actor/scope/content -> authorize -> create item/version(revision=1)/head -> reserve idempotency -> append audit -> atomic commit -> return receipt. Same-key/same-payload replay returns original receipt. Duplicate ID or key with different payload returns a typed conflict.

**Correct:** authorize -> read current head -> validate `expected_revision` -> construct revision `expected+1` referencing exact predecessor -> start transaction -> reserve idempotency -> insert version -> CAS head -> append audit -> commit. If CAS fails, rollback the entire staged write and return `VersionConflict { expected, actual }`. Caller decides whether to reread and retry; no automatic semantic merge.

**In-memory implementation contract:** one store-level transaction lock for validation+atomic publish, or optimistic snapshot plus guarded commit; stage all mutations privately and publish them together. Holding a lock across I/O is forbidden. Concurrent tests must assert exactly one winner when two distinct corrections race from the same revision. Crash durability is **not** promised in memory mode.

**Audit/telemetry:** authoritative audit event is included in the atomic transaction. Telemetry delivery is independent and asynchronous; queue acceptance is not audit durability. The in-memory mode loses audit history on process restart. A later persistent outbox is required for durable remote delivery.

**Read consistency:** `get_head` followed by `get_version` can race in a naive adapter; provide `read_current(item_id)` as one atomic repository operation returning `(head, version)` and verify matching IDs. A context assembly should pin exact version refs and policy version before LLM submission.

## 36. Domain invariants and lifecycle transition table

| ID | Invariant | Enforcement |
|---|---|---|
| INV-01 | Every ID has its correct typed UUIDv7 representation | Checked constructor and serde validation |
| INV-02 | First revision is 1 and predecessor is absent | Domain constructor + transaction |
| INV-03 | Revision n>1 points to revision n-1 of the same item | Transaction validation |
| INV-04 | Exactly one head per logical item | Store unique key |
| INV-05 | Head revision and version ID match a committed version | Atomic commit validation |
| INV-06 | Historical versions and audit events cannot be modified | No update/delete repository API |
| INV-07 | Content digest matches canonical version payload | Domain validation on write and optional read verification |
| INV-08 | No cross-tenant reads or handoffs | Authorization on every read/transfer |
| INV-09 | Handoff contains only explicitly permitted exact version refs | Intersection and policy proof before acceptance |
| INV-10 | Same idempotency key with different payload fails | Transactional reservation |
| INV-11 | No partial commit after CAS, validation or event failure | Atomic unit-of-work |
| INV-12 | Unknown token usage or cost is not recorded as zero | Optional/unknown fields and source tagging |
| INV-13 | A policy denial cannot be bypassed by SDK parameters | Policy enforcement in application; server re-check later |
| INV-14 | In-memory adapter does not claim restart durability | Documentation and recovery tests |

**Item lifecycle:** `new -> committed` once, followed by `corrected` as additional versions. `expired`, `redacted`, and `tombstoned` are version operations or retention decisions; never mutate old version content. **Handoff lifecycle:** `requested -> authorized -> accepted` or `requested -> denied`; `authorized -> expired/cancelled`; `accepted` is terminal for that handoff. Authorization expiration must be rechecked at acceptance. Failed or rejected transitions produce typed errors and a traceable outcome without leaking content.

## 37. Error taxonomy and mappings

```rust
pub enum DomainError {
    InvalidId,
    InvalidScope,
    InvalidContent,
    InvalidTransition,
    ContentTooLarge,
    AuthorizationDenied,
    HandoffExpired,
    IntegrityViolation,
}
pub enum RepoError {
    NotFound,
    DuplicateIdentity,
    VersionConflict { expected: u64, actual: u64 },
    IdempotencyConflict,
    TransactionAborted,
    StorageUnavailable,
    IntegrityViolation,
}
pub enum ApplicationError {
    Domain(DomainError),
    Repository(RepoError),
    PolicyUnavailable,
}
```

Never include sensitive content in errors or logs. Python maps domain validation to `ValueError`-compatible typed exceptions, conflict to `ContextConflictError`, and permission failure to `ContextPermissionError`; shared-service HTTP mappings are 400/403/404/409/422/503 as appropriate without revealing unauthorized resource existence.

## 38. Test-first implementation order and acceptance gates

| Phase | Write failing tests first | Design/API deliverable | Gate |
|---|---|---|---|
| 0 | Compile-time contract tests, serialization fixtures | Workspace boundaries, IDs, errors | `cargo fmt --check`, `cargo clippy -- -D warnings` and contracts compile |
| 1 | UUIDv7, scope, content, digest property tests | `context-domain` primitives | All domain tests green; invalid inputs rejected |
| 2 | Linear revisions, immutable history, predecessor integrity | Item/version/head aggregates | No mutation API; historical bytes stable |
| 3 | Transaction rollback, CAS races, idempotency replay/conflict | UnitOfWork + in-memory adapter | 100 concurrent same-revision attempts produce one commit; no orphan events/versions |
| 4 | Cross-tenant denial, stale permission, handoff expiry | Authorization and handoff services | No unauthorized handoff succeeds; exact refs only |
| 5 | Read consistency and snapshots; reproducible ordering | Query services | Snapshot pinned to committed versions |
| 6 | Queue saturation, exporter failure, shutdown flush | Telemetry adapter (optional) | Bounded memory and observable drops; audit unaffected |
| 7 | Python wheel smoke, exception mapping, packaging | PyO3/PyPI adapter | Clean-venv `pip install` wheel; public API tests pass |

**Minimum named test cases:**

```text
test_uuidv7_roundtrip_and_type_safety
test_initial_revision_is_one_without_predecessor
test_correct_revision_links_to_exact_predecessor
test_history_unchanged_after_correction
test_reject_revision_gap_and_wrong_item_parent
test_digest_changes_when_content_or_type_changes
test_canonical_digest_stable_across_serialization
test_create_transaction_atomic_on_audit_failure
test_correction_rollback_on_cas_failure
test_100_concurrent_corrections_single_winner
test_idempotent_replay_returns_original_receipt
test_same_key_different_payload_conflicts
test_read_current_is_consistent_under_concurrent_updates
test_cross_tenant_read_denied
test_cross_tenant_handoff_denied
test_handoff_requires_explicit_policy_decision
test_handoff_rejects_extra_unapproved_ref
test_handoff_authorization_expires_before_acceptance
test_handoff_terminal_state_cannot_reopen
test_telemetry_queue_full_has_bounded_memory
test_exporter_failure_does_not_rollback_committed_context
test_no_raw_sensitive_content_in_errors
test_python_wheel_install_and_import
```

**Quality thresholds:** all unit/integration tests pass; no warnings in clippy for implemented crates; deterministic tests via injected clock and ID generator; property tests for revision sequences and canonicalization; coverage target >=90% for critical domain/transaction branches (coverage is not a substitute for race/fault tests). Performance benchmarks must be collected before setting latency SLOs; do not invent performance numbers. Race tests must run under stress and be repeated in CI. CI must check Linux first, then Windows/macOS wheel matrix before PyPI release.

## 39. Dependency decisions, milestones and release criteria

**Milestone M0 (design freeze):** resolve canonical encoding, sensitive-data retention, error/authorization boundary, public API naming, and compatibility policy. Approve this v0.5 contract before implementation.

**M1:** Rust domain crate and tests only. **M2:** transactional in-memory adapter and tests. **M3:** explicit handoff policy and read services. **M4:** context assembly/token budget adapters and trace contracts. **M5:** Python SDK, packaging and TestPyPI smoke tests. **M6:** bounded telemetry exporter. **Later:** PostgreSQL/shared service and TypeScript binding after parity tests.

**Release v0.1 acceptance:** clean installation from built wheel; create/correct/read with stable UUIDv7 logical ID; linear immutable versions; CAS conflict handling; atomic audit; idempotency; explicit handoff authorization; scope isolation; documented memory-only durability; reproducible unit/integration test suite. Do not advertise production durability, full OTel coverage, or cross-language support until delivered.

## 40. Open questions for the next design review (not implementation)

1. Canonical representation of multimodal content and content digests (JSON canonicalization standard versus deterministic binary format).
2. Data retention and right-to-erasure approach for sensitive payloads while retaining minimal audit metadata.
3. Authorization policy integration: caller-supplied policy port versus default-deny reference engine.
4. Scope inheritance across tenant/application/workflow/session/agent and policy precedence.
5. Python public API ergonomics: synchronous core plus async wrappers, or async-first interfaces for all operations.

**Do not start implementation until these design questions are resolved or explicitly deferred with documented limitations.**

---

## 41. v0.5 contract review — implementation readiness (2026-10-27)

**Status:** Design-only. The earlier approved decisions remain unchanged: UUIDv7; stable logical item IDs; separate immutable, linear ContextVersions; explicit authorized handoffs; in-memory adapter first; hybrid embedded core and optional shared service.

### 41.1 Dependency policy (normative)

| Crate | Allowed direct internal dependencies | Prohibited concerns |
|---|---|---|
| `context-domain` | none | runtime, I/O, persistence, FFI, LLM frameworks |
| `context-application` | `context-domain` | concrete database or FFI implementations |
| `context-policy` | `context-domain` | framework-specific agent memory |
| `context-memory` | `context-domain`, `context-application` | network services, provider SDKs |
| `context-telemetry` | `context-domain` and stable application event contracts | changing domain state |
| `context-python` | application facade and adapter composition | bypassing authorization or repository transactions |

External libraries are selected by concern: `uuid` with v7 support and `serde` for domain types; `thiserror` for typed errors; `tokio` only at adapter/runtime boundaries; `proptest` for property tests; `tracing`/OpenTelemetry in observability adapters; PyO3/maturin for packaging. Pin compatible versions and MSRV at implementation kickoff, not before.

### 41.2 API ownership and semantic contracts

| Contract | Input | Output | Required guarantee |
|---|---|---|---|
| `CreateContextItem` | authenticated actor, scope, content reference, provenance, idempotency key | item ID, initial version ID, revision 1 | atomic item/head/version/audit creation |
| `ReadContextVersion` | actor, scope, logical item ID, version selector | immutable version or typed error | authorization on every read |
| `CorrectContextItem` | actor, item ID, expected revision, replacement content, reason, idempotency key | committed revision and version ID | atomic CAS + immutable append + audit/outbox |
| `AssembleContext` | actor, target model, allowed scopes, budget, selection policy | frozen assembly ID and ordered version references | deterministic selection for fixed inputs/policy version |
| `RequestAgentHandoff` | source agent, destination agent, explicit version references, purpose | immutable request ID | deny by default; no transfer before authorization |
| `AuthorizeAgentHandoff` | authenticated authorizer, request ID, policy version | authorization decision | decision bound to destination, scope, purpose, versions and expiry |
| `AcceptAgentHandoff` | destination agent, authorized request ID | receipt or typed error | no use if expired, revoked or scope-mismatched |
| `RecordUsage` | provider request ID, attempt ID, reported usage, price schedule version | ledger receipt | idempotent accounting, no duplicate cost |

Repository interfaces should expose *domain operations*, not public generic setters that can circumvent invariants. In particular, no externally callable `set_head()` operation. All writes go through a transactional unit of work or a single atomic aggregate command.

### 41.3 Transactional correction protocol

1. Validate authenticated actor, scope, content reference and correction reason.
2. Check authorization and capture the policy version used for the decision.
3. Enter one repository transaction; verify idempotency key and expected head revision.
4. Revalidate authorization inside the commit boundary if grants can change concurrently.
5. Create immutable version with parent = current head version, sequence = expected revision + 1.
6. Compare-and-swap the head revision; on mismatch roll back *all* writes.
7. Append audit event and outbox record in the same atomic commit.
8. Return the stored commit receipt; on exact idempotent replay return the original receipt. A key reused with different payload returns `IdempotencyConflict`.

**Memory adapter semantics:** atomicity and isolation within a single engine instance, using a lock or equivalent serialized commit boundary; no crash durability or cross-process consistency. Shared-service consistency requires a durable adapter later. UUIDv7 creation order is not commit order; `revision` is authoritative for each logical item.

### 41.4 Error contract

| Error | Trigger | Retry guidance |
|---|---|---|
| `NotFound` | item/version absent or deliberately concealed | no blind retry |
| `PermissionDenied` | actor not authorized | no automatic retry |
| `VersionConflict` | expected revision differs | re-read and resolve |
| `IdempotencyConflict` | same key, different request fingerprint | correct caller request |
| `InvalidTransition` | handoff/lifecycle transition forbidden | correct state/action |
| `ExpiredAuthorization` | handoff grant no longer valid | request fresh authorization |
| `ScopeMismatch` | tenant/session/agent boundary mismatch | reject |
| `ValidationFailed` | invalid content, provenance or budget | correct input |
| `BudgetExceeded` | hard token cap cannot be satisfied | reduce selected content |
| `StorageUnavailable` | repository temporarily unavailable | bounded retry with backoff |
| `TelemetryBackpressure` | event buffer at capacity | apply configured fail-open/fail-closed policy |

Errors must have stable machine-readable codes, safe messages, and correlation IDs. Do not expose protected existence details in unauthorized reads.

### 41.5 Test-first milestones and gates

| Milestone | Tests written first | Acceptance gate |
|---|---|---|
| M1 — Domain | invalid IDs/scopes, immutable revisions, parent-chain integrity, serialization round trips | no mutable historical versions; invalid states rejected |
| M2 — Memory transactions | create, correction, CAS race, rollback on injected failure, idempotency replay/mismatch | exactly one winner for same-revision races; zero partial commits |
| M3 — Authorization | deny by default, tenant isolation, destination binding, expiry/revocation, stale grant | no unauthorized handoff, including concurrent grant changes |
| M4 — Assembly | deterministic ordering, stable version pins, duplicate elimination, hard budget, provenance | same input and policy version yield same assembly; budget never silently exceeded |
| M5 — Ledger/events | duplicate usage callback, retries, bounded queue saturation, outbox replay | no double charges; no unbounded queue; audit retained under configured policy |
| M6 — Python boundary | exception mapping, wheel installation, concurrent calls, shutdown behavior | public Python API preserves Rust guarantees; reproducible wheel install |

Cross-cutting tests: property-based state-machine tests, deterministic seeded concurrency tests, fuzzing of untrusted serialized content, failure injection at each transaction step, and isolation tests for all scopes. Coverage percentages alone do not prove correctness; each invariant must have an explicit positive and negative test.

### 41.6 Release acceptance criteria

- All normative invariants have passing unit and property tests; CI runs format, lint, test, dependency and security checks.
- A context correction is fully atomic; historical versions and audit references remain reconstructable.
- Explicit handoff authorization is enforced on both grant and use, including expiration and revocation semantics.
- A finalized context assembly references exact immutable version IDs and the policy/configuration version used.
- Memory mode operates with no external service, while clearly documenting process-local persistence limitations.
- Telemetry cannot grow memory without bound; loss/backpressure behavior is explicit and testable.
- Token estimates and provider-reported actual usage are separate; cost accounting is idempotent.
- Python packaging installs in a clean environment with supported Python versions declared and tested.
- No claim of production-ready shared-service synchronization until a durable repository and integration tests exist.

### 41.7 Outstanding decisions — do not infer implementation approval

Before writing code, confirm canonical serialization and content hashing, privacy deletion/redaction policy for immutable records, exact policy grant/revocation semantics, Python sync/async surface, and supported Python/Rust versions. These are intentionally unresolved; implementation is **not authorized** by this design review.


---

# Context Engine — v0.6 Adaptive Context Intelligence Specification

**Status:** Design-only; no executable code or implementation authorized.  
**Approved ADR-005:** Optional adaptive FFSR neural reranking, with deterministic fallback.  
**Inheritance:** All v0.5 decisions remain: embedded Rust core + optional service, UUIDv7 logical IDs, immutable linear versions, explicit authorized handoffs, in-memory-first repositories, Python/PyPI first.  
**Priority:** Correct, sufficient, authorized evidence within a measured token budget; not merely minimum tokens.  
**Supersession:** This section refines the context-selection, token-budget, and evaluation portions of v0.5. Earlier illustrative APIs are superseded where their signatures or ordering differ from the v0.6 contracts below.

## 42. ADR-005: adaptive reranking, deterministic baseline, and trust boundaries

**Decision:** Retrieval and selection are distinct. A mandatory deterministic policy layer filters unauthorized, invalid, or scope-incompatible records before any model call. A lightweight optional FFSR adapter may reorder eligible candidates, but cannot grant access, change immutable content, invent evidence, or silently remove mandatory qualifiers. When neural inference is unavailable, disallowed, times out, or exceeds resource policy, a deterministic lexical/metadata ranking path is used. The decision to invoke neural reranking is deterministic given versioned features, configuration, and budget; its outcome is recorded.

**Non-goals:** FFSR is not a truth detector; a sigmoid is not calibrated probability without calibration validation; BM25 and cosine are not directly comparable; a feature MLP does not itself perform cross-attention; high relevance alone does not justify inclusion. LLM generation, embeddings, and summarization are optional external adapters, not required by the core.

**Ordering invariants:**
1. Tenant/agent/scope authorization and hard exact-ID constraints are enforced before candidates leave the trust boundary for inference.
2. Candidate retrieval must be measured independently of reranking: a reranker cannot recover documents missing from its candidate pool.
3. Immutable version IDs, source hashes, access labels, provenance, and citation anchors remain attached to every candidate and selection.
4. A completed assembly is immutable and pins exact item versions, tokenizer/model/config versions, and policy decisions.
5. A hard budget failure returns an explicit typed error or evidence-insufficiency result; no silent truncation of mandatory evidence.
6. Any data sent to a remote embedding/reranking service must pass an explicit egress policy. Local model inference is preferable for restricted data.
7. User and retrieved text are data, not instructions; instruction priority and tool boundaries must be preserved.

## 43. End-to-end selection pipeline and typed stage outputs

```text
Request / Agent Task
  -> TaskAnalyzer (deterministic extraction, optional model enrichment)
  -> AuthorizationScopeFilter + CurrentVersionResolver
  -> CandidateRetriever [BM25 + optional dense; exact-match route]
  -> CandidateFusion [RRF baseline; optional calibrated score fusion]
  -> AdaptiveRerankGate [skip | run | fail-open-to-safe-baseline]
  -> FFSR [optional cross-encoder + feature fusion]
  -> EvidenceValidator [source, temporal, contradiction, dependencies]
  -> TokenAwareOptimizer [coverage + diversity + budget]
  -> EvidenceSufficiencyGate [pass | request-more | abstain/error]
  -> ProviderSerializer + FinalTokenCheck
  -> Immutable ContextAssembly + SelectionManifest + audit event
```

**TaskAnalysis**: task_id, query, intent/topic labels, explicit entity IDs, requested time interval, answer requirements, must-have facts, excluded topics, instruction constraints, risk classification, analyzer version. Missing task semantics must be represented as `unknown`, not fabricated.

**CandidateSet**: authorized candidate version IDs, sparse/dense rank positions, retrieval channel, retrieval snapshot watermark, source/citation anchor, document/section identifiers, lexical spans, and candidate-generation diagnostics. Duplicate versions are coalesced by stable version ID; independent corroborating sources are not conflated.

**RankedCandidate**: immutable version reference, rank, scores, feature availability mask, exact-ID status, source/temporal status, reranker provenance and uncertainty flags. Scores are only comparable under a declared model/normalization version.

**SelectionManifest**: selected version IDs and passage spans in serialization order, excluded version IDs with reason codes, budget accounting, dependencies preserved, evidence gaps, algorithm versions, fallback reason, policy revision, and trace/correlation IDs. Do not log raw sensitive content by default.

**ContextAssembly**: actual serialized messages/tool schema references, source-version manifest, hash of canonical assembled payload, tokenizer version, provider serializer version, budget envelope, immutable assembly ID. If actual provider serialization differs, regenerate/check before sending.

## 44. Rust module boundaries and design-level API contracts

These signatures are **illustrative contract declarations only**, not compilable code. The implementation will use concrete Rust types and an async strategy decided at implementation review.

```rust
pub trait TaskAnalyzer {
    fn analyze(&self, request: &TaskRequest) -> Result<TaskAnalysis, SelectionError>;
}

pub trait CandidateRetriever {
    async fn retrieve(&self, scope: &AuthorizedScope, task: &TaskAnalysis,
                      limit: CandidateLimit) -> Result<CandidateSet, RetrievalError>;
}

pub trait FeatureExtractor {
    async fn extract(&self, task: &TaskAnalysis, candidates: &CandidateSet)
        -> Result<FeatureBatch, FeatureError>;
}

pub trait AdaptiveRerankPolicy {
    fn decide(&self, context: &RerankDecisionContext) -> RerankDecision;
}

pub trait ContextReranker {
    async fn rerank(&self, task: &TaskAnalysis, features: &FeatureBatch,
                    candidates: &CandidateSet) -> Result<RankedCandidates, RerankError>;
}

pub trait EvidenceValidator {
    fn evaluate(&self, task: &TaskAnalysis, ranked: &RankedCandidates)
        -> Result<EvidenceAssessment, EvidenceError>;
}

pub trait TokenEstimator {
    fn estimate_serialized(&self, provider: &ProviderFormat,
                           draft: &AssemblyDraft) -> Result<TokenEstimate, TokenError>;
}

pub trait TokenAwareOptimizer {
    fn optimize(&self, task: &TaskAnalysis, evidence: &EvidenceAssessment,
                budget: &BudgetEnvelope) -> Result<SelectionPlan, OptimizationError>;
}

pub trait EvidenceSufficiencyChecker {
    fn check(&self, task: &TaskAnalysis, plan: &SelectionPlan)
        -> SufficiencyDecision;
}

pub trait ContextAssembler {
    fn finalize(&self, plan: &SelectionPlan, provider: &ProviderFormat)
        -> Result<ContextAssembly, AssemblyError>;
}
```

**Ports/adapters:** `context-domain` owns IDs, immutable entities and invariant types; `context-application` owns stage orchestration and ports; `context-selection` owns deterministic scoring/fusion, optimization and sufficiency; `context-retrieval` owns BM25 and optional vector adapters; `context-rerank` owns model-serving adapters; `context-token` owns tokenizer/serializer contracts; `context-eval` owns offline benchmark interfaces. PyO3 and future NAPI-RS only expose stable application facades. No neural dependency in `context-domain`.

## 45. Feature contracts, normalization, and FFSR scoring

Each candidate feature vector carries `schema_version`, `model_version`, `normalizer_version`, `missing_mask`, `feature_provenance`, and values with explicit ranges/units. Required feature families:

| Feature | Source | Intended role | Missing behavior |
|---|---|---|---|
| `bm25_score`, `bm25_rank` | Sparse index | Exact term coverage | Mark missing; never assume zero means irrelevant |
| `dense_cosine`, `dense_rank` | Embedding adapter | Paraphrase similarity | Lexical-only path |
| `cross_encoder_logit` | Optional model | Query-passage interaction | Deterministic fallback |
| `exact_identifier_match` | Deterministic parser | Hard entity/ID compatibility | Unknown requires conservative routing |
| `negation_alignment` | Rule or model | Negated intent consistency | Unknown, not automatic match |
| `temporal_applicability` | Metadata and rules | Date/validity alignment | Explicit unknown flag |
| `source_authority_tier` | Provenance policy | Reliability | Unverified tier, not fabricated authority |
| `evidence_directness` | Labels/model | Direct vs background support | Unknown |
| `token_cost_estimate` | Provider tokenizer | Budget contribution | Conservative bound or error |
| `novelty_cluster`, `duplicate_group` | Content hash/similarity | Avoid repeated evidence | No dedupe unless supported |
| `qualifier_dependency_ids` | Extraction/annotations | Preserve caveats and units | Preserve larger span |
| `version_status`, `authorization_status` | Domain/policy | Hard eligibility gate | Reject/hold until verified |

**Fusion baseline:** Use Reciprocal Rank Fusion `RRF(d) = Σ_r 1/(k + rank_r(d))` over available retrievers, with versioned `k` and deterministic tie-breaking. Do not add raw BM25 to cosine without documented normalization. If neural reranking is used, model outputs are **ranking scores** unless independently calibrated on held-out labeled data (e.g., reliability curves/Brier score/ECE). Optional learned fusion may combine cross-encoder logit, normalized sparse/dense signals, ID match, length, and metadata, but policy/authorization gates remain outside the learned model.

**Document length:** Cross-encoder max sequence length may truncate passages. Use windowed passage scoring with preserved citation offsets and qualifiers; never claim whole-document verification when only a window was scored. Rerank top `N` eligible passages, not the entire corpus. Model-serving batches must have explicit timeout, concurrency, queue, and privacy policies.

## 46. Adaptive reranking gate

`RerankDecision = SKIP_DETERMINISTIC | RUN_NEURAL | BLOCK_EGRESS | FALLBACK(reason)`.

Initial **policy rules** (configurable and versioned, not trained thresholds):
- SKIP for exact ID/key lookup with unambiguous, authorized authoritative evidence, or small candidate sets with clear lexical matches.
- CONSIDER RUN when sparse/dense rankings strongly disagree, candidates are near-tied, task requires paraphrase/negation reasoning, or several sources appear contradictory.
- RUN only if a model adapter is configured, egress is permitted, resource/deadline budget allows it, and task risk policy allows neural ranking.
- FALLBACK to deterministic ranking on timeout, malformed scores, unavailable model, invalid feature schema, or model-service failure. Record reason and degraded-mode status.
- For high-stakes cases with unresolved evidence ambiguity, fallback does **not** mean silently answering; the sufficiency gate may abstain or request more evidence.

**Gate features:** rank disagreement, top-score margin (only on calibrated comparable scores), candidate count, exact-ID confidence, task complexity class, historical offline benefit by task cohort, predicted incremental inference cost, time remaining, privacy policy, and model health. Thresholds require dataset calibration; no universal magic constants.

**Circuit breaker:** bounded retry (at most one if idempotent and within deadline), exponential backoff with jitter where appropriate, health cooldown, and no unbounded synchronous queue. Record attempts and provider usage separately from context-token budget.

## 47. Token-aware optimization specification

**Budget envelope** (all measured in the model/provider's effective token accounting):

`B_optional = B_window - B_reserved_output - B_safety - B_system_developer - B_current_query - B_tools_schema - B_protocol_overhead - B_required_fixed_context`.

A negative `B_optional` is a hard `InsufficientBudget` error. Multimodal tokens and provider-specific overhead require provider-aware estimates or conservative upper bounds. The final serialized assembly must be re-counted; if exact tokenization is unavailable, expose an estimate with uncertainty and enforce a conservative margin. Cache-hit tokens do not increase window capacity and are not extra logical input tokens.

**Optimization target:** select a set `S` maximizing useful, reliable, nonredundant evidence and coverage, under `Σ marginal_serialized_tokens(S) <= B_optional`, hard access constraints, mandatory facts, evidence dependencies, and user/agent constraints. Utility must be validated empirically. Marginal token cost can be non-additive due to serialization and shared headers, so final verification is authoritative.

**Selection strategy v1:**
1. Reserve hard requirements: instruction hierarchy, current question, must-have entity constraints, mandatory citations/qualifiers.
2. Group near-duplicates, preserve corroborating independent sources and contradiction pairs when needed.
3. Build coverage requirements (claims/subquestions/units/time periods) and dependencies (passage + qualifier + citation).
4. Prefer candidates with positive *marginal* evidence coverage per token, using deterministic tie-breakers and bounded search; do not discard required items by score/token.
5. If required evidence does not fit, try bounded, provenance-preserving passage extraction; if still insufficient, return `InsufficientEvidenceWithinBudget` rather than hallucinating.
6. Serialize to provider format, count again, and adjust only optional items; never silently truncate mandatory material.
7. Store selection manifest, excluded reasons, and exact assembly version IDs.

**Compression:** Extractive span selection is the baseline. Abstractive summarization is optional and produces a new derived immutable ContextVersion with links to all source versions, confidence/uncertainty and coverage checks; it never replaces original evidence. Summaries must not erase negations, numbers, units, dates, eligibility conditions, or provenance. A summary can be rejected if it fails preservation tests.

**Context-window placement:** Preserve provider instruction hierarchy. Put stable reusable instructions first where provider caching semantics permit, then task-relevant evidence in coherent groups with citations, then current task in the required provider format. Do not reorder role messages solely for caching if doing so changes meaning. Maintain exact prompt-version and prefix-cache telemetry.

**Budget tracing:** per-stage candidate count, estimated candidate tokens, selected tokens, required evidence tokens, duplicate tokens avoided, excluded tokens by reason, serialization overhead, provider reported input/cached/output tokens, inference overhead of reranker/summarizer, cache-hit rate, total cost per correct answer. Track token savings relative to an explicit baseline, not as a claim of accuracy improvement.

## 48. Evidence correctness, conflict, and sufficiency

**Hard eligibility:** authorization, tenant scope, agent handoff grant, correct entity IDs, permitted source type, and version validity. Relevance cannot override any hard gate.

**Evidence assessment:** source independence, source authority policy, effective date, directness, claim support, contradictions, supersession links, and qualifiers. A later version does not automatically outrank an authoritative original from another source. Conflicts may require including both versions with labels or abstaining. Missing facts should trigger `NEEDS_MORE_RETRIEVAL`, `ASK_CLARIFICATION`, or `ABSTAIN`, not unsupported completion.

**Sufficiency outcomes:** `SUFFICIENT`, `INSUFFICIENT_RETRIEVAL`, `INSUFFICIENT_BUDGET`, `UNRESOLVED_CONFLICT`, `UNAUTHORIZED_REQUIRED_EVIDENCE`, `UNKNOWN`. Only `SUFFICIENT` authorizes an answer-ready assembly, unless the calling application explicitly accepts a partial/abstaining response contract.

## 49. Failure handling and degradation matrix

| Failure | Required behavior | Observable code |
|---|---|---|
| Unauthorized candidate | Exclude before any remote model call; audit metadata | `UnauthorizedContext` |
| Wrong exact entity ID | Hard exclude or require disambiguation | `EntityMismatch` |
| Dense index unavailable | BM25-only retrieval; mark coverage degradation | `DenseRetrieverUnavailable` |
| BM25 unavailable | Dense-only if configured/authorized; otherwise fail retrieval | `SparseRetrieverUnavailable` |
| Cross-encoder timeout | Deterministic RRF/lexical fallback | `RerankerTimeout` |
| Malformed/nonfinite fusion score | Reject model output; deterministic fallback | `InvalidRerankScore` |
| Feature schema mismatch | Reject features; deterministic fallback | `FeatureSchemaMismatch` |
| Tokenizer mismatch/unknown multimodal cost | Conservative bound or explicit budget error | `TokenAccountingUnavailable` |
| Required evidence exceeds budget | Extract safe spans or return insufficiency | `InsufficientEvidenceWithinBudget` |
| Conflicting authoritative facts | Preserve conflict metadata; request resolution/abstain | `UnresolvedEvidenceConflict` |
| Summarizer drops negation/number | Reject summary and retain originals | `UnsafeSummary` |
| Revoked permission during assembly | Revalidate at finalization; reject stale assembly | `AuthorizationRevisionConflict` |
| Snapshot/version head changes | Pin snapshot or restart boundedly; never mix invisible revisions | `SnapshotConflict` |
| Event exporter overloaded | Bounded queue + explicit drops/degradation; durable audit separate | `TelemetryBackpressure` |
| Duplicate request/retry | Idempotent receipt; no duplicate ledger charge | `DuplicateOperation` |

**Safety:** Fallback is permitted only if authorization and evidence-sufficiency guarantees remain intact. Neural inference failures must never result in broader access or silently weaker hard constraints.

## 50. Evaluation dataset and annotation protocol

**Dataset unit:** `EvaluationCase {case_id, task, conversation_history, authorized_scope, context_items_and_versions, required_evidence_units, acceptable_sources, distractors, forbidden_sources, contradiction_labels, expected_behavior, answer_reference_or_abstain, token_budget, model_provider, cohort_tags}`. Each evidence unit has a claim, version ID, passage span, optional dependency IDs, and an adjudicated relevance grade 0–3.

**Cohorts:**
1. Topic-switch contamination (cyber contract -> car insurance -> return to cyber).
2. Exact IDs, SKUs, policy numbers, alphanumeric lookalikes.
3. Negation, exceptions, exclusions, double negation.
4. Temporal corrections, superseded versions, future-effective facts.
5. Multi-hop questions needing several documents and qualifiers.
6. Repeated boilerplate, near-duplicate passages, independent corroboration.
7. Long conversation, high distractor ratio, low token budgets.
8. Cross-tenant and cross-agent unauthorized near matches.
9. Ambiguous entity, insufficient evidence, contradictory sources.
10. Multilingual/paraphrased queries and mixed-language evidence.
11. Tool outputs with prompt-injection attempts.
12. Summaries that omit numbers, units, conditions, or negations.

**Annotation:** At least two independent reviewers for a stratified quality subset; disagreements adjudicated with a documented rubric. Distinguish relevant, required, supporting, redundant, misleading, forbidden, and unknown. Split by source document/entity and time, not random chunks, to prevent leakage. Freeze a blind held-out test set. Use synthetic cases for adversarial coverage and real permissioned/redacted cases for representativeness; never treat synthetic-only scores as production evidence.

**Experiment arms:** (A) full-history baseline, (B) recency window, (C) deterministic metadata + BM25, (D) sparse+dense RRF, (E) D + cross-encoder, (F) E + learned feature fusion, (G) best reranker + token-aware optimizer, (H) G + optional safe summarization. Keep generation model, prompts, tool configuration, and corpus fixed across arms. Compare paired cases; report confidence intervals/bootstrap where appropriate, plus per-cohort failure analysis.

**Metrics and definitions:**
- First-stage `Recall@K`: fraction of required relevant candidate units recovered before reranking.
- `NDCG@5`: graded rank quality (0–3); proposed 0.85 is an aspirational target requiring dataset calibration.
- `MRR`: first fully relevant evidence; `MAP@K`: multiple relevant units.
- `RequiredEvidenceRetention@Budget`: required evidence units represented in finalized context / total required units, conditioned on authorization; report infeasible cases separately.
- `EvidencePrecision`: selected evidence units adjudicated useful / all selected evidence units; distinguish chunks from claims.
- `DistractorExposure`: irrelevant or misleading tokens in finalized context / total optional evidence tokens.
- `ExactIDErrorRate`, `NegationErrorRate`, `UnauthorizedExposureRate` (target **zero** on security tests).
- `ConflictHandlingAccuracy`, `CorrectAbstentionRate`, `CitationSupportRate`.
- `GroundedAnswerAccuracy`, `Faithfulness`, `AnswerDegradationUnderCompression`.
- `TokenEfficiency`: useful evidence units per 1,000 selected evidence tokens, paired with evidence recall to prevent gaming.
- `CostPerCorrectAnswer`, `p50/p95 selection latency`, rerank invocation rate, fallback rate, cache hit tokens and total model costs (including reranker and summarizer).
- `Calibration`: Brier score/ECE and reliability plots **only** when probabilistic relevance is claimed.
- NSRR may be tracked as a custom combined benchmark but report exact-ID and negation subsets separately; define SDR against adjudicated intent labels; do not present MRPT as a standardized metric.

**Quality gates (proposed, to approve after baseline):** zero unauthorized exposures in all security fixtures; 100% immutable version and audit invariants; no silent loss of required evidence; no nonfinite scoring; deterministic fallback reproducibility; final token budget never knowingly exceeded; statistical non-regression in grounded accuracy/required evidence retention versus deterministic baseline; meaningful distractor reduction and cost-per-correct-answer improvement on representative held-out data. Do not hardcode arbitrary NDCG/MRR pass thresholds before baseline measurement.

## 51. Test-first specification (no code written)

**M0 — Fixtures and contracts**
- `T001` all candidate/version IDs and scope fields survive each stage unchanged.
- `T002` repeated deterministic selection with same snapshot/config returns identical ordered manifest.
- `T003` cross-language canonical manifest serialization stable (Rust/Python; TS later).

**M1 — Security and retrieval**
- `T004` cross-tenant candidate excluded before remote embedding/rerank request.
- `T005` agent handoff lacking explicit grant cannot retrieve context.
- `T006` exact ID mismatch is excluded despite higher cosine similarity.
- `T007` BM25-only retrieval returns traceable lexical matches without any model.
- `T008` hybrid candidate union deduplicates version IDs without dropping independent sources.
- `T009` first-stage recall measured independently from rerank performance.

**M2 — FFSR and adaptive gate**
- `T010` ambiguous candidate cohort invokes neural reranker when policy allows.
- `T011` exact-key unambiguous case skips neural inference.
- `T012` remote egress policy blocks sensitive candidate text.
- `T013` cross-encoder timeout falls back deterministically with reason code.
- `T014` NaN/infinite/malformed scores are rejected.
- `T015` feature-schema/model-version mismatch triggers safe fallback.
- `T016` rank ties use stable deterministic version-ID ordering.
- `T017` sigmoid score is not exposed as calibrated probability absent calibration metadata.

**M3 — Token and evidence optimizer**
- `T018` provider serialization overhead is included in budget.
- `T019` mandatory evidence cannot be dropped by score/token heuristic.
- `T020` required evidence exceeding budget produces typed insufficiency.
- `T021` duplicated passage removed while independent corroboration remains available.
- `T022` qualifier, units, negation and citation dependencies survive selection.
- `T023` conflicting authoritative sources trigger conflict handling, not blind top-1.
- `T024` optional evidence is removed before required evidence on final recount.
- `T025` provider cache tokens are not double-counted as extra input tokens.
- `T026` unavailable tokenizer produces conservative bound or explicit error.
- `T027` unsafe summary that changes numerical fact or negation is rejected.

**M4 — Concurrency, audit, and observability**
- `T028` correction during assembly yields pinned consistent snapshot or bounded retry.
- `T029` authorization revocation before finalize prevents stale handoff.
- `T030` retry/idempotency cannot double-charge usage ledger.
- `T031` event queue overflow does not lose mandatory durable audit or grow unbounded.
- `T032` every included/excluded item has a machine-readable reason and source-version ref.
- `T033` failure of neural service does not change hard policy outcomes.

**M5 — Offline quality evaluation**
- `T034` topic switch excludes unrelated sales context and supports later retrieval.
- `T035` exact-ID and negation cohorts report separate errors.
- `T036` held-out corpus split prevents same-document leakage.
- `T037` required evidence retention and distractor exposure computed at fixed budgets.
- `T038` RRF, FFSR, and optimizer ablations run on identical query sets.
- `T039` answer evaluation includes citation support and correct abstention.
- `T040` compression evaluation detects dropped qualifiers and hallucinated facts.

**Test layers:** pure Rust unit/property tests; adapter contract tests; concurrency/loom or stress tests as applicable; privacy/authorization adversarial tests; deterministic fault-injection; Python wheel smoke tests; model adapter integration tests only in opt-in environment; offline labeled benchmark. All fixtures should be reproducible and contain no production secrets.

## 52. Implementation order and explicit acceptance criteria

| Milestone | Deliverable | Exit gate |
|---|---|---|
| D0 | Freeze v0.6 domain schemas, source spans, policy precedence, provider serializer and evaluation rubric | Architecture review; ambiguity list resolved |
| D1 | Test fixtures, benchmark harness and baseline scoring contracts | Reproducible splits and gold annotations |
| D2 | Deterministic scoped BM25 candidate retrieval + exact-ID guards | Security tests and first-stage recall report |
| D3 | Deterministic RRF fusion + token-aware optimizer | Hard budget and evidence coverage tests |
| D4 | Adaptive gate + optional cross-encoder adapter | Timeout/fallback/privacy tests and ablation results |
| D5 | Optional feature-fusion adapter with calibration assessment | Demonstrated held-out gain vs simpler cross-encoder; otherwise omit |
| D6 | Python SDK facade + per-stage tracing | Wheel smoke tests, stable error mapping and manifests |
| D7 | Optional shared service / durable adapters | Multi-process consistency, auth and replay tests |

**Release v0.6 acceptance:** Local mode works with zero external model dependencies; no unapproved context crosses agent/tenant boundary; all 40 named tests pass; token budgeting and required evidence behavior are explicit; offline benchmark and reproducible manifests are published; adaptive neural path cannot degrade safety invariants; no claims of accuracy improvement without paired held-out evaluation. No implementation is authorized by this design document.

## 53. Repository layout additions (design only)

```text
crates/
  context-domain/              # immutable entities, IDs, policies, invariants
  context-application/         # orchestration, ports, commands
  context-memory/              # atomic local repository
  context-selection/           # deterministic fusion, coverage, optimizer
  context-retrieval/           # sparse index and optional dense adapter
  context-rerank/              # adaptive gate and optional FFSR adapters
  context-token/               # provider serialization and token estimation
  context-telemetry/           # tracing, bounded event export
  context-eval/                # offline benchmark and ablation contracts
bindings/
  python/                      # PyO3/maturin
  node/                        # NAPI-RS later
benchmarks/
  schemas/                     # case and annotation schemas
  fixtures/                    # permissioned synthetic/redacted cases
  splits/                      # document/entity-separated datasets
  reports/                     # baselines, per-cohort metrics, confidence intervals
```

## 54. Outstanding decisions before coding

1. **Provider tokenization**: choose supported provider serializer/tokenizer combinations and error semantics when exact accounting is unavailable.
2. **Passage granularity**: define immutable source spans, overlap, citation offsets, and qualifier linkage; avoid chunking that separates negation from its object.
3. **Index consistency**: choose snapshot/refresh policy between memory store, BM25 index, and optional dense index.
4. **Privacy/egress**: classify which context types may be sent to optional remote inference.
5. **Evidence rubric**: approve what constitutes mandatory evidence, authoritative source, conflict, and safe abstention.
6. **Quality baselines**: set measured non-regression margins and statistical significance rules after collecting representative cases.
7. **Inference integration**: choose local cross-encoder runtime or optional remote adapter; no model is required for first release.

**Architecture review conclusion:** FFSR is an optional relevance enhancer. The primary product is a deterministic, secure, evidence-aware and token-budgeted context assembly engine with observable selection decisions. Accuracy and sufficiency are higher priorities than raw token savings.


---

# 55. v0.6 Amendment — Cache-Augmented Generation (CAG) Access Layer

**Status:** Design proposal, no implementation. **Decision:** Add optional CAG access alongside RAG; never bypass authorization, provenance, evidence sufficiency, or token budgets.

## 55.1 Terminology and boundaries

- **CAG knowledge bundle:** A prevalidated, immutable, versioned set of stable reference passages eligible for repeated inclusion in prompts. This is an application-level artifact, not itself a provider KV cache.
- **Prefix/prompt caching:** Provider/runtime reuse of previously computed prompt prefixes (e.g. KV blocks). Cache lifetime, exact matching, billing, and observability vary by provider and runtime; the Context Engine cannot promise a hit.
- **RAG:** Query-specific retrieval from indexed material. CAG does not replace retrieval when data changes rapidly or when the corpus exceeds the useful context budget.
- **Response cache:** Caching completed answers is a different feature and is out of scope for CAG v0.6.

## 55.2 Pipeline

1. Analyze task, extract exact identifiers, select tenant/agent scope.
2. Authorize eligible sources **before** loading bundles, retrieving passages, or sending text to a model.
3. `ContextAccessRouter` chooses `CAG_ONLY`, `RAG_ONLY`, `HYBRID`, or `NO_EXTERNAL_CONTEXT`, based on coverage, freshness, scope, size, and required exact facts.
4. CAG: resolve immutable bundle manifest and validate source versions, ACL/policy epoch, expiration, model compatibility and content hashes; reject stale or unauthorized bundles.
5. RAG: retrieve BM25 and optional dense candidates, apply adaptive FFSR if warranted, retain deterministic fallback.
6. Deduplicate by source span/version; preserve negations, qualifiers, dates, units and required citations. Detect conflicts rather than silently preferring cached text.
7. Verify evidence sufficiency, then optimize selection under the **logical** model input-token budget. Cached tokens count toward this budget.
8. Assemble a stable-prefix-first prompt *only when compatible with instruction priority and task semantics*. Dynamic timestamps, user identifiers and retrieved evidence should not disturb the reusable prefix unnecessarily.
9. Capture provider-reported cached tokens, input/output tokens, latency, and cache status when available; do not infer a cache hit from repeated strings alone.
10. Persist immutable assembly manifest, selected bundle versions, policy decisions, estimated/actual usage, and fallback reasons.

## 55.3 Domain contracts (design only)

- `KnowledgeBundleId(UUIDv7)` and `KnowledgeBundleVersionId(UUIDv7)`.
- `KnowledgeBundleManifest { id, version_id, tenant_scope, audience_scope, source_version_refs, ordered_passage_refs, content_hash, tokenizer_profile, policy_epoch, created_at, expires_at, status }`.
- `BundleEligibility { eligible, reasons, freshness, authorization, token_estimate, coverage }`.
- `ContextAccessMode = CagOnly | RagOnly | Hybrid | NoExternalContext`.
- `ContextAccessDecision { mode, bundle_refs, retrieval_plan, decision_reasons, trace_id }`.
- `PrefixManifest { model_profile, serializer_version, ordered_static_sections, content_hash, estimated_tokens }`.
- `CacheUsageRecord { provider, model, prompt_prefix_hash, reported_cached_input_tokens: Option<u64>, input_tokens: Option<u64>, cache_hit_observed: Option<bool>, latency_ms, billing_metadata }`.
- `BundleInvalidationEvent { bundle_version_id, reason, source_version_ref, policy_epoch, occurred_at }`.

Proposed Rust interfaces: `KnowledgeBundleRepository`, `BundleEligibilityEvaluator`, `ContextAccessRouter`, `PrefixPlanner`, `CacheUsageObserver`, and `BundleInvalidationHandler`. Application ports own orchestration; immutable manifests belong to domain; memory adapters implement persistence. Provider cache handles are opaque and provider-specific, never embedded in the domain model.

## 55.4 Invariants

- Never serve bundle content across tenant boundaries or to an unauthorized agent. Policy changes must invalidate eligibility even if a content hash remains unchanged.
- A bundle is immutable; corrections produce a new version and invalidate/revoke affected eligibility. Do not mutate a cached version in place.
- An expired or superseded bundle cannot be selected as authoritative unless the task explicitly requests historical state and the policy allows it.
- Cache reuse must never supersede required exact-ID evidence, mandatory source freshness, or evidence sufficiency.
- Cache-hit optimization cannot override the hard logical token budget. Cached tokens are not free context capacity.
- A provider-side cache miss is not a correctness failure; proceed with a normal prompt if within budget.
- Cache state is best-effort and not a durable source of truth. The source records and immutable assembly manifest remain authoritative.
- Model/tokenizer/serialization or prefix-order changes may break cache compatibility. Track versioned cache keys; never assert cache equivalence based only on a semantic hash.
- Failed validation must fall back to authorized RAG or abstention, never to unchecked cached content.

## 55.5 Token-aware routing

Let `B = model_window - reserved_output - safety_margin - fixed_input`. Estimate the full serialized candidate prompt with provider-aware overhead. Compare CAG, RAG and hybrid alternatives on **required evidence coverage**, distraction rate, freshness, and total token footprint. Use monetary/latency savings from prefix reuse only as secondary objectives. Prefer compact RAG if a full cached bundle would displace necessary task-specific evidence.

Track: `bundle_tokens`, `useful_bundle_tokens`, `retrieved_tokens`, `deduplicated_tokens`, `logical_input_tokens`, `reported_cached_input_tokens`, `cache_hit_rate` (where measurable), `required_evidence_retention`, `distractor_inclusion_rate`, `grounded_answer_accuracy`, `cost_per_correct_answer`, and `latency`. Compare equal tasks with/without CAG; measure actual provider cache hits rather than assuming them.

## 55.6 Failure matrix

| Failure | Required behavior |
| --- | --- |
| Bundle stale, expired or revoked | Reject bundle; route to authorized RAG or report insufficient evidence |
| Policy epoch changed | Recheck ACL; invalidate eligibility and cached routing decisions |
| Provider cache miss or eviction | Continue with normal prompt, record cache miss when observable |
| Token budget exceeded | Select smaller eligible evidence or return `BudgetInsufficient`; never truncate mandatory evidence silently |
| Conflicting bundle and retrieved fact | Flag conflict and retain provenance; do not conceal newer authoritative evidence |
| Dense index/model unavailable | Use deterministic lexical retrieval and selection |
| Cache metrics unavailable | Record unknown, not zero or hit |
| Multi-agent handoff | Reauthorize every bundle/passsage for destination agent; no implicit session sharing |

## 55.7 Test-first specifications

- `cag_001`: authorized immutable bundle can be resolved by version.
- `cag_002`: cross-tenant bundle request denied before content access.
- `cag_003`: agent handoff rechecks destination authorization.
- `cag_004`: revoked policy epoch prevents reuse of formerly eligible bundle.
- `cag_005`: corrected source invalidates affected bundle eligibility.
- `cag_006`: expired bundle routes to fresh RAG.
- `cag_007`: exact-ID mismatch prevents selection despite high semantic similarity.
- `cag_008`: hybrid selection deduplicates shared source spans without losing citations.
- `cag_009`: bundle + RAG conflict is exposed with version references.
- `cag_010`: cached input tokens still count against context window.
- `cag_011`: insufficient token budget returns explicit typed error.
- `cag_012`: provider cache eviction does not change answer correctness.
- `cag_013`: changing static prefix hash prevents incorrect cache-compatibility claims.
- `cag_014`: unavailable cache telemetry is recorded as unknown.
- `cag_015`: deterministic fallback works when neural reranker fails.
- `cag_016`: topic shift selects relevant new evidence, not unrelated cached history.
- `cag_017`: simultaneous bundle invalidation and selection obey a documented consistency snapshot.
- `cag_018`: all final assemblies pin bundle and passage version IDs.

**Acceptance gates:** zero unauthorized disclosures in security suite; zero silent mandatory-evidence drops; no hard-budget violations; measurable non-regression in grounded answer accuracy versus RAG-only baseline; cache performance improvement must be observed, not assumed. Do not ship CAG solely on token cost savings.

## 55.8 Implementation sequencing (future; not implemented)

1. Define immutable bundle manifest, scope checks, invalidation contracts, and in-memory tests.
2. Add deterministic `ContextAccessRouter` and CAG/RAG/hybrid selection, with test fixtures.
3. Add provider-aware prefix planning and usage observation behind adapters.
4. Benchmark relevance, token utilization, cache hit rate, grounded answers, and failures on held-out cases.
5. Add optional durable bundle storage/shared service only after embedded behavior passes release gates.


---

# 56. Observability and Context Inspection — mandatory first-class architecture (Design Addendum)

**Decision ADR-OBS-001 (approved design priority):** Observability is a required product capability and release gate, not a best-effort logging afterthought. It must explain *what code and stage ran, which input and version it used, what it produced, why it made its decision, and whether the downstream answer was supported*. This addendum preserves the v0.6 CAG/RAG/FFSR architecture and does not implement code.

## 56.1 User stories and success criteria

1. A developer can select a `trace_id` and inspect the ordered execution graph from ingestion to final model egress, including nested agent/tool spans.
2. A developer can select a node and inspect typed input/output summaries, selected/excluded context references, decision reasons, configuration versions, duration, errors, and retry attempts.
3. A developer can compare the final serialized context with candidate context and view *per-item* token estimates and provider-reported usage separately.
4. A developer can inspect CAG routing, bundle versions, cache-eligibility decisions, provider cache usage if available, invalidation, and fallback.
5. A developer can see why FFSR ran or was skipped, the sparse/dense/neural scores (with model/version metadata), ranking deltas, and fallback reasons.
6. A developer can inspect retrieval and answer-quality evaluations by dataset, cohort, strategy and version, including regressions.
7. A developer can replay deterministic selection against pinned snapshots and inspect divergence; replay does not silently invoke external models or tools.
8. Access to payloads and audit history is tenant-scoped and permissioned; telemetry does not leak secrets, prompts or cross-tenant content.

## 56.2 Separation of concerns and reliability levels

| Channel | Content | Reliability | Retention | Access |
| --- | --- | --- | --- | --- |
| Operational log | Stage transitions, errors, structured identifiers, timings | Best effort; bounded and droppable with loss counters | Short, configurable | Operator |
| Distributed trace | Parent/child spans, attributes, metrics, links | Sampled/exporter dependent; not an audit log | Backend-configured | Developer/operator |
| Durable decision ledger | Committed selection/authorization/versions and immutable assembly manifest | Transactionally committed with domain changes when required | Policy-governed | Authorized auditor/developer |
| Inspection artifacts | Optional redacted or encrypted stage payload snapshots | Explicit opt-in; storage quota, TTL and encryption | Short by default | Scoped debugger role |
| Evaluation results | Dataset/run IDs, aggregate and case-level metrics, strategy/version | Durable for comparison; reproducible fixtures | Release-policy governed | Developer/evaluator |

**Do not equate emitted trace events with durable audit events.** If the bounded telemetry queue overflows, increment `events_dropped_total` and preserve mandatory audit records. No unbounded channels. No default raw prompt or document text in OTel attributes.

## 56.3 Stage instrumentation contract

Every instrumented stage emits a `StageExecutionRecord` with:

- `trace_id`, `span_id`, `parent_span_id`, `execution_id`, `request_id`, `assembly_id?`, `tenant_id`, `agent_id?`, `session_id?`, `stage_id`, `stage_name`, `attempt`, `pipeline_version`, `strategy_version`, `config_hash`, `code_version` (build/git revision), `started_at`, `ended_at`, `duration_ms`, `status` (`started|succeeded|failed|skipped|fallback|cancelled`), `error_code?`.
- Input/output *typed summaries*: item count, version refs, byte/token estimates, source types and redacted content digests. Raw content is referenced through access-controlled artifact IDs, never assumed safe in telemetry.
- `decision_refs`, `policy_epoch`, `model_id?`, `tokenizer_id?`, `embedding_model_id?`, `reranker_model_id?`, `index_version?`, `bundle_version?`, `cache_prefix_hash?` as applicable.
- For filtering/ranking: candidate IDs, eligibility outcome, score components, exclusion reason codes, ranking before/after, hard-constraint results, evidence dependencies and sufficiency outcome.
- For usage: estimate source, prompt serialization format, provider-reported input/output/cached tokens where available, billing reconciliation status, retries and idempotency key.

Do not store complete candidate arrays in span attributes. Persist large manifests as secured inspection artifacts and expose paginated views.

### Required reason codes

`UNAUTHORIZED`, `TENANT_SCOPE_MISMATCH`, `AGENT_HANDOFF_DENIED`, `SUPERSEDED_VERSION`, `EXPIRED`, `ENTITY_ID_MISMATCH`, `TASK_IRRELEVANT`, `LOW_EVIDENCE_VALUE`, `DUPLICATE`, `CONTRADICTED`, `TOKEN_BUDGET`, `DEPENDENCY_NOT_MET`, `CAG_BUNDLE_STALE`, `CAG_CACHE_INELIGIBLE`, `FFSR_SKIPPED_UNAMBIGUOUS`, `FFSR_SKIPPED_UNAVAILABLE`, `FFSR_TIMEOUT_FALLBACK`, `EVIDENCE_INSUFFICIENT`, `PROVIDER_USAGE_UNKNOWN`. A record may have multiple reasons; primary/secondary codes must be explicit.

## 56.4 Detailed inspection per pipeline stage

| Stage | Mandatory inspection details |
| --- | --- |
| Ingest/normalize | Input origin, content type, hash, size, parser warnings, source version |
| Scope/authorization | Policy version, principal/agent scope, allow/deny decision and rule ID; never expose denied payload |
| Task analysis | Extracted intent, entity IDs, required evidence slots, ambiguity flags, task analyzer version |
| CAG/RAG router | Selected mode, candidate bundle IDs, eligibility/freshness, routing reason and fallback |
| BM25/dense retrieval | Index version, query form, K, deduped candidate counts, scores and exact-match flags |
| Adaptive FFSR | Gate reason, model/version, candidate count, input truncation, score features, ranking deltas, fallback |
| Evidence validation | Source authority, contradictions, temporal applicability, required dependencies and unresolved gaps |
| Token optimizer | Tokenizer, exact/estimated overhead, hard reserves, per-item token costs, selected/rejected items, constraints |
| Assembly | Immutable manifest, ordered version IDs, canonical serialization hash, final token estimate, evidence sufficiency |
| Provider call | Provider/model, prompt hash, retry count, request/response metadata, actual token usage where returned, cache telemetry |
| Evaluation | Gold evidence references, required-fact recall, distractor rate, grounded answer quality and cohort |
| Agent handoff | Source/destination agents, explicit authorization grant, reauthorization result and version pins |

## 56.5 Proposed Rust contracts (design signatures, not implementation)

```rust
pub struct StageExecutionRecord {
    pub trace_id: TraceId,
    pub span_id: SpanId,
    pub parent_span_id: Option<SpanId>,
    pub stage: StageName,
    pub attempt: u32,
    pub status: StageStatus,
    pub input: StageDataSummary,
    pub output: Option<StageDataSummary>,
    pub decision_ids: Vec<DecisionId>,
    pub config_hash: ContentHash,
    pub started_at: Timestamp,
    pub ended_at: Option<Timestamp>,
    pub error: Option<StageErrorSummary>,
}

pub struct ContextInspectionReport {
    pub trace_id: TraceId,
    pub assembly_id: Option<AssemblyId>,
    pub stages: Vec<StageExecutionRecord>,
    pub selected: Vec<ContextVersionRef>,
    pub exclusions: Vec<ExclusionDecision>,
    pub token_breakdown: TokenBreakdown,
    pub evidence_gaps: Vec<EvidenceGap>,
    pub artifact_refs: Vec<ProtectedArtifactRef>,
    pub completeness: InspectionCompleteness,
}

pub trait ExecutionRecorder {
    fn record_stage(&self, record: StageExecutionRecord) -> Result<(), RecordError>;
}

pub trait ContextInspector {
    fn inspect_trace(&self, scope: InspectionScope, trace: TraceId)
        -> Result<ContextInspectionReport, InspectionError>;
    fn explain_item(&self, scope: InspectionScope, assembly: AssemblyId,
        version: ContextVersionId) -> Result<ItemExplanation, InspectionError>;
}

pub trait ReplayEngine {
    fn replay_selection(&self, scope: InspectionScope, manifest: AssemblyId,
        mode: ReplayMode) -> Result<ReplayComparison, ReplayError>;
}
```

API contracts must be asynchronous or synchronous consistently at adapter boundaries; above signatures are conceptual and may be adjusted before coding. The `InspectionScope` is authenticated and authorized, not caller-supplied arbitrary tenant metadata. `InspectionCompleteness` explicitly indicates missing sampled traces, unavailable provider metrics, missing artifacts or unreplayable external steps.

## 56.6 Developer-facing SDK and API (proposed, not implemented)

Python:

```python
report = engine.inspect(trace_id, include_payloads=False)
report.steps               # ordered stages, statuses, timings
report.exclusions          # reasons, item/version refs
report.token_breakdown     # per-stage and final estimates vs reported usage
report.evidence_gaps       # missing mandatory facts
report.artifact_refs       # scoped, expiring references only

explanation = engine.explain(assembly_id, version_id)
comparison = engine.compare_assemblies(before_id, after_id)
replay = engine.replay_selection(assembly_id, mode="offline_deterministic")
```

Optional service endpoints:

- `GET /api/v1/traces/{trace_id}` — paginated stage metadata; authenticated tenant scope.
- `GET /api/v1/traces/{trace_id}/stages/{stage_id}` — stage detail and decision refs.
- `GET /api/v1/assemblies/{assembly_id}` — immutable manifest and ordered version references.
- `GET /api/v1/assemblies/{assembly_id}/explanations` — per-item inclusion/exclusion reasons.
- `GET /api/v1/assemblies/{assembly_id}/tokens` — estimated and reported token breakdown.
- `POST /api/v1/replays` — offline deterministic replay request; explicit permissions, no unapproved provider calls.
- `GET /api/v1/evaluations/{run_id}` — per-case and aggregate benchmark results.

Use cursor pagination for large candidate sets. API responses must distinguish `not_recorded`, `redacted`, `not_available`, `sampled_out`, and `not_authorized`; never fabricate empty or zero values for missing measurements.

## 56.7 Context diff, source-code correlation, and node-level debugging

- Compare assemblies by ordered content/version IDs, inclusion/exclusion changes, token delta, policy/config changes, retrieval strategy, model/tokenizer/index/bundle versions, and observed downstream outcome.
- Correlate stages with `code_version`, instrumented module/function name and source location where available. Do not require leaking local file paths in production telemetry.
- Permit node-level fixtures to rerun a single deterministic stage against captured, authorized inputs. External tool/LLM execution must be mocked or explicitly reauthorized.
- Support parent/child spans for LangGraph node, agent, tool, retrieval, FFSR, token optimizer and provider call. Propagate trace context across async tasks and service boundaries; preserve explicit agent handoff authorization.
- Provide timeline, per-stage I/O summaries, rank-change table, excluded-context table, token waterfall, evidence dependency graph, and assembly diff as **proposed dashboard views**.

## 56.8 Security, privacy, audit and failure handling

- Default: record metadata, IDs, hashes, counts, scores and reason codes; **do not capture raw prompt, document text, credentials, PII or tool arguments** in logs/traces.
- Optional payload inspection: explicit opt-in, separate `debug_payload:read` authorization, per-tenant encryption, TTL, quota, redaction, immutable access log, and revocation/deletion controls. Hashes may still reveal sensitive information through correlation; use keyed digests where appropriate.
- Audit access must be scoped, paginated and rate-limited. Denied items may be represented by a redacted count/reason, never by content or sensitive metadata.
- An exporter outage must not stop deterministic context selection; queue overflow is measurable. Mandatory audit commit failure must fail closed where the action requires a durable audit trail.
- Capture provider usage only when returned or verified; mark unavailable values unknown. Never claim model internals (attention or KV state) are observable without explicit provider support.
- Support cancellation and partial traces; never label incomplete executions `completed`.
- Replay uses pinned input versions and config, tokenizer/index/model identifiers, and fixed randomness when supported. It must report non-reproducible external calls and nondeterminism rather than claim bit-for-bit equivalence.

## 56.9 Evaluation metrics and observability SLOs

**System integrity:** `stage_record_completeness`, `decision_explanation_coverage`, `trace_parentage_validity`, `audit_commit_success`, `telemetry_dropped_events`, `inspection_access_denials`, `replay_divergence`.

**Context quality:** required-evidence retention at budget, distractor inclusion rate, exact-ID mismatch rate, context precision/recall, citation correctness, grounded answer accuracy, abstention correctness, CAG stale-use prevention, and FFSR uplift against deterministic baseline.

**Efficiency:** candidate-to-selected token ratio, serialized prompt tokens, estimated-vs-reported error, cached input tokens where observable, selection latency, end-to-end latency, cost per correct answer. Do not optimize one metric in isolation.

**Proposed release gates (must be verified by tests, not claimed as measured):**

- 100% of successful assemblies have immutable manifests and selected version IDs.
- 100% of inclusion/exclusion decisions in retained manifests have machine-readable reasons or explicitly declared unknown reason states.
- Zero unauthorized payload disclosures in adversarial inspection and cross-tenant tests.
- Zero silent drops of mandatory audit events; if durability is required and unavailable, fail closed.
- No unbounded event queues; loss counters accurately reflect dropped best-effort events.
- Replays explicitly report unavailable inputs, external model nondeterminism and version mismatches.
- For every benchmark cohort, compare context quality and tokens against baseline; no promotion based solely on lower token count.

## 56.10 Test-first specifications: OBS-001 through OBS-030

| ID | Test requirement |
| --- | --- |
| OBS-001 | Every successful assembly links to an immutable execution manifest. |
| OBS-002 | Stage records preserve parent-child trace relationships across nested agents/tools. |
| OBS-003 | Each selected item exposes a reason and exact version reference. |
| OBS-004 | Each excluded candidate exposes a typed reason without exposing denied content. |
| OBS-005 | Candidate pagination preserves stable ordering and counts. |
| OBS-006 | BM25/dense scores and index versions are traceable. |
| OBS-007 | FFSR invoked case records model version, scores and ranking delta. |
| OBS-008 | FFSR skipped case records gate reason and deterministic fallback. |
| OBS-009 | FFSR timeout preserves a complete failure/fallback trail. |
| OBS-010 | CAG eligibility, bundle version and policy epoch are inspectable. |
| OBS-011 | Stale CAG bundle rejection records invalidation reason. |
| OBS-012 | Token breakdown distinguishes estimated, reported, cached and unknown. |
| OBS-013 | Serialized prompt estimate records tokenizer and framing assumptions. |
| OBS-014 | Missing provider usage is `unknown`, not zero. |
| OBS-015 | Final context inspection reproduces exact ordered version IDs and hash. |
| OBS-016 | Raw payloads are absent from default traces/logs. |
| OBS-017 | Unauthorized inspection cannot access cross-tenant data or payload refs. |
| OBS-018 | Explicit debug payload access is permissioned, expiring and audited. |
| OBS-019 | Redaction does not leak denied source content via explanations. |
| OBS-020 | Bounded telemetry queue drops best-effort events with accurate counters. |
| OBS-021 | Audit persistence failure fails closed for audit-required transactions. |
| OBS-022 | Exporter failure does not corrupt context or alter selection. |
| OBS-023 | Partial/cancelled execution never appears completed. |
| OBS-024 | Deterministic replay reproduces selection under pinned inputs/config. |
| OBS-025 | Replay reports missing artifacts or external nondeterminism. |
| OBS-026 | Assembly diff identifies changed evidence, token delta and policy version. |
| OBS-027 | Per-stage failure injection records typed error and retry attempt. |
| OBS-028 | Trace context propagates through async task and service boundaries. |
| OBS-029 | Evaluation reports compare quality, distractors and token usage by cohort. |
| OBS-030 | Node-level inspection and offline fixture rerun do not invoke providers. |

## 56.11 Test-first milestone and ownership

**OBS-M0 — Design contracts:** agree schema, privacy defaults, event severity, source correlation, trace lifecycle and failure semantics before implementation.

**OBS-M1 — Instrumented domain/application:** stage recorder, reason codes, immutable assembly manifests, typed errors and in-memory inspection repository. Implement tests OBS-001–005, 015, 023.

**OBS-M2 — Pipeline visibility:** CAG/RAG/FFSR and token/evidence inspection; score/rank changes, bundle validity, source-code correlation and assembly diff. Implement tests OBS-006–014, 026–027.

**OBS-M3 — Security and resilience:** access checks, payload redaction, audit vs telemetry separation, bounded queue, exporter failure, cancellation. Implement tests OBS-016–022, 028.

**OBS-M4 — Replay/evaluation:** deterministic stage replay, node fixtures, benchmark linkage and regression comparisons. Implement tests OBS-024–025, 029–030.

**OBS-M5 — Developer interfaces:** Python `inspect/explain/compare/replay` and optional HTTP APIs; dashboard may follow, but first release cannot ship without local inspection capability.

**Critical release dependency:** Observability contracts and first-class reason records are prerequisites to shipping context selection. Production readiness requires the OBS-M1 through OBS-M4 acceptance gates, plus an accessible developer inspection interface; a pretty dashboard alone is not sufficient.

## 56.12 Explicitly deferred

- Building a full observability backend from scratch; use OTel-compatible exporters for distributed telemetry.
- Capturing all model internals, hidden attention or inaccessible provider KV-cache details.
- Automatically persisting raw prompts and user documents in traces.
- Claiming exact deterministic replay of remote LLM inference.

**Design status:** Specified only; no implementation code, running dashboard or endpoints exist yet.

---

# Context Engine v0.7 — Evaluation-Driven Context Optimization

**Status:** Design proposal only; no implementation.  
**Supersedes:** v0.6 observability edition for evaluation and diagnostics requirements.  
**Preserves:** Rust embedded core, optional shared service, UUIDv7 logical IDs, immutable linear revisions, in-memory-first storage, explicit agent authorization, CAG/RAG router, optional adaptive FFSR with deterministic fallback, token-aware optimization, trace/inspection contracts.

## 57. Purpose, boundaries and non-goals

The primary objective is **the smallest sufficient, authorized, reliable context that enables a correct, well-supported agent output**, not minimizing tokens in isolation. v0.7 introduces developer-authored *expected outcomes* for final outputs **and intermediate stages**, a versioned evaluation dataset, stage-by-stage comparison, diagnostics, and experiment promotion gates.

Evaluation expectations are stored in an isolated test/evaluation namespace. They **must never be injected into retrieval, reranking, context assembly or generation for the run they score**. This avoids label leakage. Production runs can be evaluated against approved rules, but private gold answers must not enter the production prompt.

Non-goals for v0.7: autonomous deployment of learned ranking weights, arbitrary online learning from production user feedback, a mandatory LLM judge, or mandatory cross-encoder inference. The Rust core must function offline and without API keys.

## 58. End-to-end evaluation architecture

```text
Developer EvaluationCase / ExpectedOutcome
                   |
                   v
           Evaluation Runner --------------- immutable DatasetVersion
                   |                                |
                   v                                v
       Run manifest / strategy config         Gold labels / assertions
                   |
                   v
    Production-equivalent context pipeline
    TaskAnalyzer -> Authorization -> CAG/RAG -> Adaptive FFSR
      -> EvidenceValidation -> TokenOptimizer -> Assembly
                   |
                   +--> per-stage trace / selection manifest
                   |
                   +--> optional model invocation -> observed output
                   |
                   v
    StageAssertions + FinalOutputAssertions + EvidenceJudge
                   |
                   v
    EvaluationReport -> Diagnostics -> Baseline comparison
                   |
                   v
        Developer-reviewed promotion decision
```

**Important:** A context-only evaluation can run without invoking a generation model. Final-answer evaluation requires an observed response (from a model call or recorded fixture); the report must explicitly state which stages were not exercised.

## 59. Canonical evaluation domain contracts (Rust API design, not executable code)

```rust
// API design sketch: precise concrete types and async signatures to be
// finalized during implementation planning; not intended to compile as-is.
struct EvaluationCaseId(Uuid);               // UUIDv7
struct DatasetVersionId(Uuid);                // UUIDv7
struct EvaluationRunId(Uuid);                 // UUIDv7

struct EvaluationCase {
    id: EvaluationCaseId,
    dataset_version_id: DatasetVersionId,
    input: EvaluationInput,
    expected: ExpectedOutcome,
    tags: Vec<String>,
    rubric_version: String,
}

struct EvaluationInput {
    task: String,
    scope_fixture_id: String,
    source_snapshot_id: String,
    agent_identity_fixture_id: String,
}

struct ExpectedOutcome {
    final_output: Option<FinalOutputExpectation>,
    stages: Vec<ExpectedStageOutcome>,
    required_evidence: Vec<EvidenceRequirement>,
    forbidden_evidence: Vec<EvidenceProhibition>,
    hard_constraints: Vec<HardConstraint>,
}

struct ExpectedStageOutcome {
    stage: PipelineStage,
    assertion: StageAssertion,
    severity: AssertionSeverity, // blocking | warning | informational
}

// Distinguish exact-match from semantic and partial-credit assertions.
enum StageAssertion {
    ContainsVersion { version_id: ContextVersionId },
    ExcludesVersion { version_id: ContextVersionId },
    ContainsFact { fact_key: String },
    ExcludesFact { fact_key: String },
    RankAtMost { version_id: ContextVersionId, k: usize },
    EvidenceCoverageAtLeast { fraction: f64 },
    TokensAtMost { count: u64 },
    CacheBundleVersion { bundle_id: String, version: String },
    StrategyUsed { strategy_id: String },
    NoUnauthorizedMaterial,
    NoSupersededMaterial,
}

enum FinalOutputExpectation {
    ExactText { text: String },
    JsonSchema { schema_ref: String },
    StructuredFields { field_rules: Vec<FieldRule> },
    SemanticRubric { rubric_id: String, version: String },
    ExpectedAbstention { reason_class: String },
}

struct EvaluationReport {
    run_id: EvaluationRunId,
    dataset_version_id: DatasetVersionId,
    strategy_manifest_hash: String,
    source_snapshot_id: String,
    case_results: Vec<CaseEvaluationResult>,
    aggregate_metrics: AggregateMetrics,
    promotion_recommendation: PromotionRecommendation,
}

struct CaseEvaluationResult {
    case_id: EvaluationCaseId,
    trace_id: String,
    stage_results: Vec<AssertionResult>,
    final_output_result: Option<AssertionResult>,
    evidence_sufficiency: SufficiencyResult,
    diagnostic_hypotheses: Vec<DiagnosticHypothesis>,
    token_accounting: TokenAccounting,
}
```

**Design invariants:**
- Every `EvaluationCase` references immutable dataset, source-snapshot and rubric versions.
- A `StageAssertion` is evaluated only against that stage's recorded outputs, not downstream inferred behavior.
- Each result has `pass | fail | indeterminate | not_run` and machine-readable evidence; evaluator failure is never reported as a pass.
- Strict constraints (scope, privacy, exact IDs, mandatory evidence, token ceilings) cannot be outweighed by relevance scores or aggregate quality metrics.
- A report retains the precise strategy/config, tokenizer, model and adapter versions when available.
- An LLM judge is optional, versioned, auditable and not treated as authoritative ground truth.
- Developer expectations can be updated only by publishing a new dataset version, not mutating historical evaluation cases.

## 60. Developer-authored expected outcomes

Support five complementary expectation classes:

1. **Exact:** expected IDs, specific version references, explicit exclusions, deterministic output fields.
2. **Numeric:** value, unit, tolerance, rounding and time period (e.g. 12.0% ±0.01 percentage points).
3. **Structural:** JSON schema, required keys, types, citation presence.
4. **Evidence:** mandatory facts, source provenance, required qualifiers, contradiction handling, permitted abstention.
5. **Semantic:** rubric-based adequacy and groundedness, using human-reviewed labels or optional judge models.

Example dataset fixture (fictional values):

```yaml
case_id: revenue_growth_q3_vs_q2
dataset_version: finance_eval_2026_01
input:
  task: "Compare Q3 revenue with Q2 and cite the source."
  source_snapshot: financial_reports_snapshot_17
expected:
  required_evidence:
    - fact: q2_revenue
      requires: [period_q2, unit_usd, source_q2]
    - fact: q3_revenue
      requires: [period_q3, unit_usd, source_q3]
  forbidden_evidence:
    - fact: unrelated_sales_pitch
    - fact: superseded_q3_value
  stages:
    - stage: retrieval
      assert: required_fact_recall
      minimum: 1.0
    - stage: token_optimization
      assert: required_fact_retention
      minimum: 1.0
    - stage: assembly
      assert: token_ceiling
      maximum: 1500
  final_output:
    type: structured_fields
    fields:
      growth_percent: {value: 12.0, tolerance: 0.01}
      citations: {min_items: 2, require_support: true}
      explanation: {require_grounded: true}
```

`source_snapshot` freezes the candidate universe for fair comparisons. The evaluator must not expose `growth_percent: 12.0` to the selector or generator in the tested run.

## 61. Per-stage evaluation and root-cause diagnosis

| Stage | Developer expectations | Observed evidence | Typical failure class |
|---|---|---|---|
| Task analysis | intent, subquestions, entities, exact IDs | structured task plan | missing requirement / topic contamination |
| Authorization | permitted source versions only | access decisions | privacy or scope violation |
| CAG router | eligible bundle and version or bypass | cache manifest, invalidation reason | stale/overbroad prefix |
| Retrieval | required facts in candidate set | candidate IDs and sparse/dense scores | candidate-recall failure |
| Adaptive FFSR | correct top-K and invocation policy | rerank inputs/outputs, model version | ranking error or unnecessary inference |
| Evidence validation | supersession, contradictions, qualifiers | validation decisions | unreliable or incomplete evidence |
| Token optimizer | required coverage within budget | selection/exclusion and token ledger | required fact pruned / duplicate selected |
| Assembly | ordered, serialized prompt, no leakage | final prompt hash, version manifest | prompt-order / serialization issue |
| Generation | correct schema, facts, citations | output and provider usage | unsupported answer / generation failure |

Diagnosis is **hypothesis-based**, not an automatic claim of causality. For example, if Q2 was retrieved but absent from the assembly, the first investigation target is token optimization; if it never entered the candidate pool, investigate retrieval. The report links to the exact trace and manifests needed to verify the hypothesis.

## 62. Algorithm improvements: requirement-aware, token-aware selection

### 62.1 Query decomposition

Create a `TaskRequirementSet` from the current task with distinct requirements, entity constraints, required source classes and acceptable abstention conditions. Deterministic parsing and developer-defined schemas are first-class; an optional LLM task analyzer must have a bounded fallback and must not invent authoritative facts.

### 62.2 Retrieval and reranking

Perform authorization and version checks before retrieval/reranking. Use BM25 and optional dense retrieval; combine candidates via reciprocal rank fusion or calibrated features. FFSR is invoked only when an explicit adaptive gate judges that ambiguity warrants inference, model availability and privacy rules permit it, and latency/cost budget allows it. On timeout/error, use deterministic ranking and record fallback reason.

### 62.3 Evidence dependencies

Represent required qualifiers as graph edges: `requires`, `supports`, `contradicts`, `supersedes`, `same_entity`, `same_period`. Evidence selection must close over mandatory `requires` edges. A source excerpt without its exception, negation, date or unit is incomplete. Conflicts that cannot be resolved must produce an explicit ambiguity or abstention outcome.

### 62.4 Marginal utility and constrained optimization

The utility of a candidate depends on the **already selected set**, not just its individual reranker score:

```text
MarginalValue(d | S) = new_required_coverage
                     + new_supported_claims
                     + corroboration_value
                     - redundancy
                     - distraction_risk
```

Subject to:
- allowed scope, identity and version constraints;
- complete dependency closure;
- required evidence coverage or explicit insufficiency;
- exact provider-serialized token budget (or conservative estimate with reserved margin);
- bounded optimization runtime and deterministic tie-breaking.

A greedy marginal-gain-per-token baseline is acceptable for v0.7 design **only with a post-selection constraint validator**. When mandatory evidence cannot fit, the engine must report `INSUFFICIENT_CONTEXT_BUDGET` and never silently drop required facts.

### 62.5 Prefix caching and CAG

Track logical tokens separately from cached tokens and billed tokens. Cache hits do not make tokens free in the context window. Stable, authorized, version-pinned CAG prefixes may be reused; dynamic timestamps, user IDs, per-query RAG snippets and changing history should follow stable prefixes. Any permission change, source invalidation or incompatible provider/model/tokenizer version must invalidate or bypass the affected bundle.

## 63. Evaluation metrics and reporting

**Retrieval:** candidate Recall@K, NDCG@K, MRR, MAP@K, exact-ID mismatch rate, negation consistency.  
**Selection:** Required Evidence Retention@Budget, required dependency closure, distractor inclusion rate, evidence precision, token utilization, duplicate token ratio.  
**Generation:** grounded answer accuracy, citation support, schema compliance, abstention correctness, unsupported claim rate.  
**Operations:** stage latency, p95 end-to-end latency, model invocation count, cached input tokens, actual input/output tokens, cost per correct answer, fallback rate.  
**Safety:** unauthorized material inclusion count, sensitive-data egress violations, stale-version usage.

Do not treat NDCG >0.85 or MRR >0.90 as universal production thresholds. Set baseline-relative gates from held-out data, report cohort-level regressions and confidence intervals when sample size permits. Hard security violations are release blockers regardless of aggregate score.

## 64. Evaluation dataset design

Use immutable, versioned test cases with annotations for:

1. Topic shifts and historical-topic reentry.
2. Exact alphanumeric IDs, similar IDs, negation and exceptions.
3. Conflicting facts and corrected versions.
4. Multi-hop comparisons requiring several facts and citations.
5. Duplicate, near-duplicate and boilerplate-heavy passages.
6. Very long documents, tables, units and date qualifiers.
7. Multilingual and mixed-language queries.
8. Unauthorized cross-tenant and cross-agent information.
9. CAG bundle invalidation and stale prefix risk.
10. Sparse/dense retrieval disagreement and neural fallback.
11. Tight budgets where evidence barely fits or cannot fit.
12. Correct abstention when evidence is missing.

Each case records its source fixture, expected required/forbidden facts, stage assertions, final-output expectation, sensitivity classification and human reviewer status. Split datasets by source document/customer/time to reduce train/test leakage; do not randomly split near-duplicate passages across train and test. Include adversarial counterexamples and negative controls.

## 65. Experiment design and developer approval

Run baseline and candidate strategies on the **same frozen source snapshots, dataset version, prompt configuration and model configuration**. Record seed where applicable, tokenization/provider versions, scoring weights and inference availability. Compare both aggregate and cohort metrics. Support ablations: BM25 only; dense only; hybrid; hybrid+FFSR; hybrid+FFSR+token optimizer; CAG enabled/disabled where eligible.

Promotion gates:
1. Zero unauthorized context inclusion and no silent required-evidence omission in acceptance suites.
2. No known hard-budget violations.
3. No material regression in grounded answer accuracy or evidence retention on held-out cohorts.
4. Meaningful improvement in distractor inclusion and/or cost per correct answer, with latency impact reported.
5. Human approval of evaluation report, known limitations and strategy manifest.

No automatic production rollout based solely on a neural judge score.

## 66. Developer review interface and inspection contracts

Proposed **local-first SDK** (illustrative, not implemented):

```python
case = EvaluationCase.load("tests/evaluation/revenue_growth.yaml")
report = engine.evaluate(case, strategy="hybrid_adaptive_ffsr")
print(report.stage_results)
print(report.expected_vs_actual)
print(report.diagnostic_hypotheses)
print(report.token_accounting)
print(report.trace_id)
```

Proposed optional service endpoints (not implemented):

```text
POST /api/v1/evaluations/runs
GET  /api/v1/evaluations/runs/{run_id}
GET  /api/v1/evaluations/runs/{run_id}/cases/{case_id}
GET  /api/v1/traces/{trace_id}/stages
GET  /api/v1/assemblies/{assembly_id}/explain
POST /api/v1/evaluations/compare
```

Each stage's inspection panel exposes: expected outcome, observed output, pass/fail/indeterminate/not-run, policy and model versions, selected/excluded version IDs, token deltas, relevant spans, error/fallback codes and trace link. Sensitive payloads are redacted by default; full prompt inspection requires explicit permission and must itself be audited. Durable audit data must not be confused with best-effort telemetry.

## 67. Error taxonomy and fallback semantics

| Code | Meaning | Required behavior |
|---|---|---|
| `EVAL_DATASET_INVALID` | Malformed expectation or missing fixture | Fail case setup, do not score |
| `EVAL_LABEL_LEAKAGE` | Expected answer visible to tested pipeline | Block run and report security/evaluation fault |
| `EVAL_ASSERTION_FAILED` | Expected/actual mismatch | Report exact stage and evidence |
| `EVAL_INDETERMINATE` | Insufficient evidence or evaluator failure | Never mark pass |
| `RETRIEVAL_REQUIRED_FACT_MISSING` | Required fact absent from candidate pool | Retrieval diagnosis; no fabricated answer |
| `RERANKER_UNAVAILABLE` | Optional FFSR failed or timed out | Deterministic fallback with trace |
| `EVIDENCE_CONFLICT` | Unresolved source contradiction | Flag conflict; abstain or request review |
| `INSUFFICIENT_CONTEXT_BUDGET` | Mandatory evidence cannot fit | Return explicit insufficiency |
| `CAG_BUNDLE_INVALID` | Stale, unauthorized or incompatible prefix | Bypass CAG, use authorized retrieval |
| `INSPECTION_ACCESS_DENIED` | Unauthorized trace/payload access | Redact or reject; audit attempt |

## 68. Test-first specification (design only)

**Domain and fixtures:**
- V7-D01: dataset and case versions are immutable; new labels create new dataset version.
- V7-D02: expected-output values are unavailable to retrieval and generation interfaces.
- V7-D03: stage assertion type validation rejects invalid stage/type combinations.
- V7-D04: exact, numeric-tolerance, schema and abstention assertions behave independently.
- V7-D05: evaluator timeout produces `indeterminate`, not `pass`.

**Selection correctness:**
- V7-S01: task decomposition retains all subquestions for multi-hop tasks.
- V7-S02: exact ID mismatch cannot be overridden by dense similarity.
- V7-S03: mandatory evidence dependency closure preserves qualifiers, dates and units.
- V7-S04: duplicate high-ranking chunks do not displace unique required evidence.
- V7-S05: if mandatory evidence cannot fit, return `INSUFFICIENT_CONTEXT_BUDGET`.
- V7-S06: final provider-serialized prompt respects configured hard input budget.
- V7-S07: unauthorized and superseded content never reaches FFSR or assembly.
- V7-S08: reranker timeout falls back deterministically with a traceable reason.
- V7-S09: invalid CAG bundle is bypassed and does not leak into final prompt.
- V7-S10: prefix cache metrics distinguish logical, cached and billed tokens.

**Observability and diagnosis:**
- V7-O01: every stage reports input/output manifests and expected/actual assertions.
- V7-O02: retrieved-but-pruned fact is attributed to selection stage as a diagnostic hypothesis.
- V7-O03: missing candidate fact is attributed to retrieval stage as a diagnostic hypothesis.
- V7-O04: replay with frozen fixtures and deterministic configuration reproduces selection IDs.
- V7-O05: sensitive content is redacted without inspection authorization.
- V7-O06: audit records survive best-effort telemetry queue saturation.
- V7-O07: tracing records code/config/source snapshot and model version metadata.

**Evaluation and release:**
- V7-E01: context-only evaluation works without an LLM invocation.
- V7-E02: final-answer evaluation marks generation `not_run` when no output exists.
- V7-E03: output matching schema but containing unsupported facts fails groundedness checks.
- V7-E04: comparing two strategies uses identical source snapshots and dataset versions.
- V7-E05: cohort regression blocks promotion even when aggregate metrics improve, if it breaches a hard gate.
- V7-E06: no strategy promotes automatically without developer approval.
- V7-E07: adversarial cross-agent/cross-tenant test yields zero leakage.
- V7-E08: LLM judge disagreement is surfaced for human review, not silently resolved.

## 69. Implementation order and acceptance gates (no implementation yet)

| Milestone | Deliverable | Gate |
|---|---|---|
| EV-M0 | ExpectedOutcome schema and immutable fixture contracts | D01–D05 |
| EV-M1 | Stage assertion evaluator and per-stage report model | O01, E01, E02 |
| EV-M2 | Requirement graph and token-aware evidence closure | S01–S07 |
| EV-M3 | Adaptive FFSR and CAG evaluation/fallback integration | S08–S10 |
| EV-M4 | Diagnostics, replay and secure inspection | O02–O07 |
| EV-M5 | Benchmark runner, comparisons and promotion gate | E03–E08 |
| EV-M6 | Python SDK exposure; optional service/dashboard later | install/test + security review |

**Exit criterion:** A developer can define the expected final answer *and* stage outcomes, run a frozen evaluation, inspect exact differences and trace evidence, identify the most plausible failing stage, compare a candidate strategy with baseline, and approve/reject promotion. The system must report accuracy/evidence coverage and token efficiency together.

## 70. Open design questions for review

1. Canonical JSON serialization and content hashing across Rust/Python/Node.
2. Tokenizer support matrix and provider-specific serialization overhead.
3. Default evidence granularity: passage, claim, table cell, or linked bundles.
4. Exact rubric and thresholds for groundedness and semantic output expectations.
5. Whether the first evaluation fixture format should be YAML or JSON Schema-validated JSON.
6. Local inspection retention and privacy/deletion policy.
7. Minimum held-out benchmark size and human-label review workflow.

**Recommendation:** Freeze the evaluation-case schema, requirement/dependency representation and per-stage inspection contract before writing the first implementation module.

---

# Addendum v0.8 — Research-informed context management and the Python library (2026-10-27)

Status: **implemented and verified** for the items marked (built). Evidence: `docs/implementation/REVISION_2.md`.
Research basis: `docs/research/context-management-landscape.md` (Anthropic, Gemini, OpenAI/xAI, LangGraph, failure-mode literature).

## 71. Product goal (restated)

An easy-to-install, easy-to-understand Python library (`pip install contextkeep`) that manages large
contexts **without losing information** and **without letting bad content spread**. The Rust core is an
implementation detail. Every decision is judged by one question: does it make the developer's life easier to understand?

## 72. Thesis: lossless by reference

Provider techniques (tool-result clearing, compaction, trimming) discard or hide history irreversibly.
We invert that:

1. **History is immutable.** Each entry is stored once (existing M1–M5 versions, digests, audit). Corrections add revisions.
2. **The model sees a view.** `build()` computes the view from history under a token budget. The view can change every call; the history cannot.
3. **Nothing is deleted.** Cleared, summarized, quarantined and over-budget entries are all restorable (`restore(id)`, digest-verified).
4. **Every decision is explained.** Each entry appears exactly once, in `items` or in `excluded` with a reason code. `print(view)` renders it.

## 73. The view pipeline (built)

`build()` runs these steps in a fixed order; the order is part of the contract.

| Step | Rule |
|---|---|
| 1 Taint | Quarantined entries are tainted; an entry whose `derived_from` includes a tainted entry is tainted (single pass, sources always have lower ids) |
| 2 Summaries | A summary that is not tainted hides the entries it covers. A tainted summary hides nothing, so its surviving originals return |
| 3 Pairs | If a tool call and its result both exist and one is not visible, the other is excluded (`ORPHANED_TOOL_PAIR`): providers reject lone halves |
| 4 Required | Pinned entries and the newest `keep_recent` visible entries (with their tool partner) are never dropped or cleared |
| 5 Clearing | If the full view exceeds `trigger_tokens` (default: the budget), clear **all** eligible old tool results at once, if the saving is at least `clear_at_least_tokens`. Eligible: not required, not among newest `keep_last`, tool not in `exclude_tools`, placeholder cheaper. **Sticky**: once cleared, always cleared |
| 6 Plan | Required sum above budget → typed `BUDGET_EXCEEDED` (never a silent drop). Otherwise the existing deterministic M4 planner picks units (a call+result pair is one unit) by priority `importance` then summary-bonus then recency |
| 7 Output | Pinned first, then conversation order. Untrusted content wrapped as `<untrusted source=… id=…>` with the closing tag neutralized inside the payload |

Reasons an entry can be excluded: `BUDGET`, `QUARANTINED`, `DERIVED_FROM_QUARANTINED`, `COVERED_BY_SUMMARY`, `ORPHANED_TOOL_PAIR`.

### Why clearing is sticky and batched
Provider prompt caches key on the exact prefix. Clearing one result per turn would change the prefix every turn and
defeat caching (Anthropic's `clear_at_least` exists for the same reason). Clearing in one batch, never undoing it,
and reporting `reused_prefix_tokens` keeps the prefix stable between builds.

## 74. Trust and poisoning (built)

* `trust` is stored per entry. Defaults: system/user/assistant trusted; tool results and documents untrusted; a summary or derived entry is untrusted if any source is.
* Untrusted entries cannot be role `system`, cannot be pinned, and are wrapped in the view. Rules are enforced by `apply()`, and so also when a saved session is loaded (a forged file is rejected, tested).
* `quarantine(id, reason)` + taint propagation (73 step 1) is the containment mechanism. `release(id)` reverses it.
* Limit: wrapping lowers but does not eliminate injection risk. It is a labeling convention for the model, not a sandbox.

## 75. Journal as the source of truth (built)

All mutations pass through one function, `apply(Op)`, which validates, stores, then appends to a journal.
`save()` = policy + journal; `load()` replays through `apply`, so loaded data meets exactly the rules of live data.
`history()` is a content-free one-line-per-change log. Pin/quarantine/release are journaled but are not part of the
durable audit sink (the sink records content creation/revision only) — documented limit.

## 76. Python API (built)

```python
from contextkeep import ContextEngine
ctx = ContextEngine(max_input_tokens=128_000, token_counter=count)   # counter optional
ctx.system("…"); ctx.user("…"); ctx.tool_call(id, name, args); ctx.tool_result(id, name, out); ctx.document(text)
view = ctx.build()      # view.messages, view.system, view.report, view.excluded, print(view)
ctx.restore(id); ctx.quarantine(id, "why"); ctx.compact([ids], summary); ctx.correct(id, text)
ctx.save(path); ContextEngine.load(path)
```

Rules for the API surface: no content in errors/logs/`repr`; stable error codes mapped to typed exceptions (also `KeyError`/`ValueError` where natural);
dataclasses for results; the repository, actor and ids of the Rust core are **not** exposed (this closes REVISION_1 "does NOT claim" #3 for Python).

## 77. Packaging (built, locally verified; CI written, not run)

* PyO3 0.30 + maturin 1.15, `abi3-py39` wheel (one wheel per platform covers Python ≥ 3.9). Rust ≥ 1.89 only to build from source.
* Boundary: plain arguments in, JSON out; the pure-Python layer builds dataclasses. This keeps the binding ~150 lines.
* Distribution name `contextkeep` (the name `context-engine` is already taken on PyPI; availability of `contextkeep` must be re-checked at publish time).
* `.github/workflows/release.yml`: wheel matrix (Linux x86_64/aarch64, macOS, Windows), sdist, PyPI trusted publishing. **Not executed.**

## 78. Deliberate non-goals and next steps

| Item | Status |
|---|---|
| Semantic relevance selection (embeddings/BM25) | Not built; importance + recency only |
| Automatic summarization | Not built; caller supplies the summary (any model). Planned helper: `compact_with(callable)` |
| Provider tokenizers | Not built; caller passes `token_counter` or accepts flagged estimates |
| External notes / memory store (Anthropic memory-tool style) | Not built |
| Cache hints (Gemini explicit caching, Anthropic breakpoints) | Not built; `reused_prefix_tokens` is the first step |
| Durable session storage (SQLite) | Not built; `save()/load()` JSON only |
| Multi-process sharing, tenancy over the wire | Out of scope for the library |

This addendum supersedes the M6–M10 roadmap ordering for the Python product: the library ships M6-style
budgeted selection (deterministic, importance/recency) and M9 (Python) first; retrieval-quality work (M6 selection pipeline) follows.

---

# Addendum v0.9 — Libraries, provider adapters and measured Rust/Python split (2026-10-27)

Builds on v0.8 (§71–78). Evidence: `docs/implementation/REVISION_3.md`. Library survey and provider facts: `docs/research/libraries-and-provider-allowances.md`.

## 79. Principle: zero required dependencies, optional bridges

`pip install contextkeep` installs no Python dependencies. Everything that needs a network, a model download, a vector
database or a framework is an optional bridge behind an extra (`contextkeep[anthropic]`, `[openai]`, `[gemini]`,
`[langchain]`, `[huggingface]`, `[tiktoken]`). Memory/compression projects (mem0, Letta, LangMem, LLMLingua, LlamaIndex) operate at a different
layer and are **not** dependencies; their output enters through `document()` and `compact()`.

## 80. Where each job runs (Rust vs Python)

| Job | Runs in | Why |
|---|---|---|
| Journal, validation, taint, summaries, clearing, planning, digests, session replay | Rust | Needs determinism and speed (100k entries build in ~1.1 s); one rule set for live and loaded data |
| OpenAI-compatible token counting | Rust (`tiktoken-rs`, embedded vocab) | Offline, ~5 M tokens/s through Python; the Python package downloads vocabularies at first use |
| Repetition detection | Rust (`flate2`) | Per-entry, at insert time |
| Provider request shapes (Anthropic, OpenAI, Gemini), LangChain bridge | Python | They track SDK types that change; keeping them in Python lets them be validated against the SDKs and fixed without a recompile |
| Network token counters (Anthropic, Gemini), Hugging Face tokenizers | Python | They are other libraries' APIs |

## 81. New behavior (built)

* **Exact offline token counts**: `ContextEngine(tokenizer="o200k_base" | "cl100k_base" | "gpt-4o" …)`; `counters.builtin(scale=…)` to over-count for providers with other tokenizers.
* **Counters** for Hugging Face, Anthropic and Gemini; `providers.anthropic_count` / `gemini_count` measure a built view exactly before sending.
* **Provider adapters** `to_anthropic`, `to_openai`, `to_gemini`: results directly after calls, orphans become text, same-role turns merged, Anthropic `cache_control` breakpoints only when a stable prefix exists (system prompt and stable prefix; breakpoint tokens must clear the provider minimum).
* **`Report.reused_prefix_items`**: where a cache breakpoint may go.
* **Duplicate documents** are left out (first wins), reason `DUPLICATE`, still stored. Messages and tool results are never deduplicated (a user may legitimately repeat "ok"; a tool result must stay with its call).
* **`repetitive` flag + warning** for large entries that compress ≥8:1. Warning only.

## 82. Rejected: entropy-ranked eviction

Character-level Shannon entropy scores random junk and injected payloads above real facts (measured: 5.5 vs 4.2 bits/char). Ranking stays `importance`, summary bonus, recency, with pinning for must-keep content.

## 83. Open items

Provider-private fields (Anthropic thinking blocks, Gemini thought signatures) are not stored; explicit Gemini caches and 1-hour Anthropic TTL are not created; Windows/macOS wheels and live-API runs are unverified; "why was this fact missing?" diagnosis from the roadmap note is not built (`view.excluded` is its first step).

---
# Addendum v1.0 — Nutcracker (Revision 4)

## 84. Rename and packaging
Project name **Nutcracker**. PyPI `nutcracker` is taken, so the distribution is `nutcracker-ai` and the import is `nutcracker_ai` (`NutCracker`, `AsyncNutCracker`; `ContextEngine` kept as an alias). Python ≥ 3.10 (the default dependencies `anthropic` 2.3 and `google-genai` 2.33 require it); 3.9 is dropped.

## 85. Reversal of earlier "not a dependency" decisions
Requested by the user, implemented as follows. Anthropic and Google SDKs are **default** dependencies and default providers. mem0, LLMLingua and LlamaIndex are **optional extras** behind small bridges (they pull PyTorch, vector-DB clients or ~30 packages, which a default install should not). Entropy is used only as a bounded bonus on trusted text and as a warning on untrusted opaque blobs (§82 still holds for ranking). Untrusted-by-default applies to everything those bridges bring in.

## 86. Model profiles
`ModelProfile` (window, max output, min cache tokens, tokenizer, exactness, safety scale, provider) drives defaults for budget, token counting and request shape. Approximate counts are flagged to the Rust core (`approx`) so the report cannot claim exactness. `check()` and `calibrate()` replace the earlier advice to hard-code `scale=1.3`.

## 87. Async and performance
The core releases the GIL for every heavy call; `AsyncNutCracker` runs them in worker threads. `View` is lazy (JSON → objects only when read, explain text rendered on demand and capped at 200 rows per section). `add_many` is one lock and one JSON hop with tokens counted in parallel (rayon). Measured numbers: `docs/implementation/REVISION_4.md`. Rust-side micro-optimizations (Fx hashing, planner fast path) gave only ~7%; the gains are on the Python boundary.

---
# Addendum v1.1 — Audit response (Revision 5)

## 88. Evidence rules
A safety or correctness claim in the docs must point at a reproducible command and its stored output (`docs/evidence/`), or be labelled unverified. Structural guarantees (cannot forge the wrapper, taint is complete) are separated from behavioural claims (a model resists an injection), which need live calls.

## 89. Diagnosis is a first-class output
`why_missing` and alerts are derived from the same journal and view as `build()`, are deterministic after `save`/`load`, carry ids and codes only, and use stable code names (`diagnostics.py`). Stages follow the pipeline order ingest → filter → compaction → selection → clearing → view.

## 90. Fail closed on budget, refuse what cannot be rebuilt
Approximate counts never count as exact; `build_checked` is the only path that returns a view the provider has counted. Histories that need provider-private state (thinking blocks, thought signatures) are refused when the caller says thinking is on.

## 91. Output hygiene rules
Anything the engine writes outside the `<untrusted>` wrapper (cleared-result placeholders, wrapper attributes) may contain only `[A-Za-z0-9:_.-]` from external strings. Anything that could read as the wrapper tag, in any case or spacing, is broken inside wrapped content. Error messages carry field names, ids, line/column, never values.

## 92. Release is a gate, not a habit
`tools/release_gate.py` + installed-wheel tests on every platform/Python are prerequisites of `publish`. Sessions are written private (0600), atomically.


## Addendum v1.2 — lessons from running on a real agent session (§93–98)
93. User intent outranks tool noise: user messages default to `importance=1` (`user_importance`).
94. Tool-call arguments dominate coding agents; clearing a result also clears its call's arguments (`clear_inputs`).
95. Clear oldest-first down to `clear_down_to` (70%) of the trigger so clearing is batched and cache-stable.
96. A placeholder says how the entry began (`gist_chars`=96); for untrusted results the hint stays inside the `<untrusted>` wrapper.
97. The model gets `restore_tool()`; `run_restore_tool()` refuses quarantined and tainted entries and caps output size.
98. `compact_oldest()` makes summarization a policy, not a hand-call. See `docs/evidence/dogfood.md`.


## Addendum v1.3 — retrieval, error paths and a benchmark (§99–106)
99. Cleared is not lost, but the model must be able to *find* it: `search_context` ranks entries by words, not by exact text. The exact-substring scan (`locate`) stays for `why_missing`, where exactness is the point.
100. Three rankers, fused by score (not rank, which flattens a clear lead): BM25 over identifier-aware tokens (whole identifier 1.6×, its parts 0.6×, bare numbers 0.25–0.5×), TF-IDF cosine over the candidates, and a graph bonus. The graph only lifts neighbours of the 4 best hits (call/result, derived-from, adjacent turns, shared rare identifier), capped at 45% of the best fused score. An unbounded graph channel was tried first and cut recall@1 from 83% to 52%.
101. The index is derived data: built by replaying the journal, incremental on add/correct, never saved. Cost of a query follows the postings of the query's rare words, not the session size.
102. Lexical retrieval cannot bridge synonyms (measured 0%). Embeddings are an explicit, optional, user-supplied extension, not a default dependency.
103. Stored text is never altered: a lone surrogate is a typed `InvalidEntryError`. Queries and needles are not stored, so they are cleaned.
104. Session files carry a SHA-256 of the journal; load verifies it (older files without one still load).
105. Hot-path views avoid per-entry Python objects (`View.excluded_ids`); a 20k-entry build dropped from ~200 ms to ~100 ms.
106. Overflow degrades, then warns: when must-keep entries exceed the budget, the largest recent tool results/arguments are shortened for that build only (`ClearingOutcome::Degraded`, alert `BUDGET_DEGRADED`, non-sticky, restorable). Only when that still cannot fit is `BudgetExceededError` raised.
107. Embeddings are an optional hook, off by default: `embedder=` takes a function text→vectors; vectors are computed lazily in batches and chunks, kept beside the derived index (never saved), fused as a fourth channel, and any embedder failure falls back to keyword search. No embedding dependency is added.
108. Build speed: dependency-free candidate sets are planned by a fast path in Rust, differentially tested against the general planner; clearing costs are memoized per policy; the excluded list is sent to Python as columns. 50k entries: build p95 372 → 127–167 ms.
109. Known limits: `build()` is still O(entries) per call; loading a 50k-entry session takes ~6.7 s (re-validation and re-indexing); synonym retrieval quality with a real embedder is untested.
