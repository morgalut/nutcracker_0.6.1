# Target structure (DDD / OOP), behaviour unchanged

This is the design that the remaining restructure steps follow. It builds on the moves listed in
`DDD_OOP_PLAN.md`; `BASELINE.md` is the pass/fail reference. It was written from the manifests and
sources in the working tree. Nothing in it was compiled or tested.

Paths are relative to `nutcracker-engine-src/` unless they start with `nutcracker-claude-code/`,
`tools/`, `docs/` or `.github/`.

## Invariants (apply to every step)

These do not change:

- public APIs: Rust public paths and signatures, public Python modules, names and signatures, MCP tool lists, CLI;
- error strings, error codes, which error wins, warning text, category and the line a warning points to;
- serialized field order (serde declaration order), including `Policy`, `ClearToolResults`, `Op`, the audit
  `Snapshot` and the PyO3 wire view;
- digests (domain labels and field order), session bytes (`context-engine.session.v1`), audit file bytes (`ctxaudit.v2`);
- storage paths: `$NUTCRACKER_HOME/claude-code/<id>.json` and its sidecars, audit `.lock` and `.tmp` files;
- crate names, library names and the wheel name.

A bug found on the way is reported, not fixed in a restructure change.

## 1. Bounded contexts and context map

### Where the code does not fit DDD

Read this first; the rest of the section uses DDD words loosely where these apply.

- **There are two models of "an entry", and the rich one is not the one with the rules.** `context-domain` has
  `ContextItem`, `ContextVersion` and `ContextHead`. The product's real behaviour (trust, taint, tool pairs,
  summaries, clearing, budget) works on the private `Slot` in `context-manager`. The manager uses the domain
  records only as its content store.
- **The core domain logic sits in an "application" crate.** `context-manager` is both the aggregate that
  enforces the product's rules and the orchestrator of storage, search and audit. Splitting it into a domain
  crate and an application crate is not part of this run.
- **Domain types are also wire formats.** `Policy`, `ClearToolResults`, `Focus`, `Op` and `EntryInfo` derive
  serde, and their declaration order is persisted or sent to Python. There is no separate DTO layer.
- **`ContextManager` is one object with `impl` blocks spread over many files.** The module split organises
  code; it does not give each concern its own encapsulated state.
- **Several crates are not on any shipped path.** No crate outside their own tests uses `context-ledger` or
  `context-assembly`. `context-auth` is used only by `context-assembly`. `context-python` reaches only
  `context-manager`, so none of the three is in the wheel.
- **Some layer labels are approximate.** `context-ledger` (in the domain folder) holds mutex-protected
  in-memory stores and a telemetry queue. `context-application` is mostly ports, plus two clock
  implementations. `context-auth` holds an in-memory denial log adapter.
- **The Python package is mostly an adapter layer** with some policy of its own (default policy, token
  calibration, budget tightening, alerts, output gist and delta). It is not layered like the Rust workspace.
- **Evaluation and release tooling are scripts**, not domain models. They get a boundary here, not aggregates.

### Context map

```text
                       context records and versioning  (context-domain; ports in context-application)
                          ^ shared kernel for records, ids, scope, digests
        +-----------------+------------------+-------------------+
        |                 |                  |                   |
 authorization/handoff    |          context window management   audit (context-audit)
 (context-auth)           |          (context-manager) ---------> implements AuditSink
        ^                 |                  |  \-------------> context-memory (record storage)
 context-assembly --------+--> context-planner <-+
                                             |
 token ledger (context-ledger): isolated     | context-python (anti-corruption layer: JSON strings, CoreError)
                                             v
                       nutcracker_ai (published Python language: NutCracker, types, errors, providers)
                          ^                                 ^
                          |                                 |
           output capture (nutcracker_ai/outputs)      evaluation (evals/)
                          ^
                          | conformist, loads on first use, fails open
           Claude Code plugin (adapter)  <---- evaluation (ab/ -> ab_results/)
                                                          |
                       release tooling (build.sh, tools/, .github/) <-- reads manifests and evidence
```

### Glossary

| Term | Meaning |
|---|---|
| Entry | One stored piece of history: message, tool call, tool result, document or summary. Never edited in place. |
| Journal / Op | The ordered list of accepted changes. A session is the policy plus the journal; `load` replays it. |
| Session | The saved JSON of one engine. In the plugin, also one Claude Code session and its file. |
| View | What is sent to the model for one build: items, exclusions and a report. |
| Build | Computing a View under a token budget. |
| Policy | The settings that control a build. |
| Focus | The task and query for one relevance-ranked build. Not journaled. |
| Clearing | Showing a placeholder instead of a tool result (and optionally its call's arguments). Sticky. |
| Degrade | Clearing required, unpinned tool entries for one build only, so that it fits. |
| Summary / compact / covers | An entry that stands in for the entries it covers. |
| Trust, wrapping | Provenance of content. Untrusted content is wrapped in tags and cannot be pinned or be a system instruction. |
| Quarantine, taint | Exclusion of an entry and of everything derived from it. |
| Supersede, version key | A newer entry replaces the current value of a fact. |
| Keys (search keys) | Extra indexed text that is never sent to the model. |
| Item, Version, Head | Record identity, one immutable revision, and the pointer to the current revision. |
| Actor, Scope | Authenticated principal and the tenant/application/session/namespace/agent boundary. |
| Handoff, grant, receipt, pin | A limited, expiring permission for one agent to read named versions of another. A `VersionPin` is unrelated to a pinned entry. |
| Candidate, manifest | Planner input and its deterministic, digested result. |
| Ref | `nc:<session prefix>:<entry id>`, the name of a stored tool output. |
| Gist, delta | The short stand-in for a large output, and the change report against an earlier run. |

### Per-context building blocks

"Port" means an interface the context depends on or offers. "None" is a real answer.

**Context window management** (`context-manager`, `context-planner`; core domain)

- Aggregate: `ContextManager` (root). Entities: `Slot`. Journaled mutations go through `apply(Op)`.
  Policy, vector indexing and build bookkeeping have separate update paths.
- Value objects: `Role`, `Kind`, `Trust`, `Policy`, `ClearToolResults`, `Focus`, `NewEntry`, `Op`, `EntryInfo`,
  `View`, `ViewItem`, `ExcludedItem`, `ExclusionReason`, `Report`, `FocusReport`, `ClearingOutcome`,
  `SearchHit`, `VersionInfo`, `TokenizerSpec`, `BatchError`. Planner: `Candidate`, `AssemblyPolicy`,
  `AssemblyManifest`, `Exclusion`.
- Domain services: build phases (`engine/build/`), `plan` and the fast path in `engine/selection.rs`,
  `engine/render.rs`, retrieval (`search/`), `redundancy`, token estimation and tokenizers, `tail_metrics`.
- Ports: no trait of its own. `EntryStore` is a concrete wrapper over `MemoryRepository`; it uses the
  `UnitOfWork` and `ContextReadRepository` traits but names the concrete type.
- Adapters: `context-python` (inbound). `MemoryRepository` and `AuditStore` (outbound, built by the manager).
- Note: `select_independent` restates part of `plan` for speed; a differential test ties them together.

**Context records and versioning** (`context-domain`, `context-application`, `context-memory`)

- Aggregate: `ContextItem` with its `ContextVersion` chain and `ContextHead`. The consistency rule is enforced
  at commit in the repository (`validate_commit`), not by one root type.
- Value objects: ids, `ContentDigest`/`DigestBuilder`, `ContextScope`, `Actor`, `PrincipalKind`,
  `ContextEvent`, `CommitReceipt`, `IdempotencyOutcome`, `DurableAuditRecord`.
- Domain services: digest profile `ctxeng.digest.v1`, `payload_digest`, scope authorization (`require_scope`).
- Ports: `ContextReadRepository`, `ContextTransaction`, `UnitOfWork`, `AuditSink`, `Clock`.
- Adapters: `MemoryRepository`, `SystemClock`, `ManualClock`.

**Authorization and handoff** (`context-auth`, plus `plan_authorized` in `context-assembly`)

- Aggregate: grant state in `HandoffRegistry` (private `Grant`, tenant policy revision).
- Value objects: `HandoffRequest`, `VersionPin`, `HandoffReceipt`, `Denial`, `ReadBasis`,
  `AuthorizedVersion`, `AuthorizedCandidate`.
- Domain services: request validation, destination matching, `AuthorizedReader`, `plan_authorized`.
- Ports: `DenialSink`; consumes `ContextReadRepository` and `Clock`.
- Adapters: `InMemoryDenialLog`. There is no authentication adapter; the caller is trusted to supply actors.
- Status: library only, not wired into the engine or the Python package.

**Audit** (`context-audit`)

- Aggregate: `AuditStore` over the private `Snapshot` (audit records, outbox, idempotency keys, lease token),
  changed and persisted atomically.
- Value objects: `AuditEvent`, `AppendReceipt`, `Delivery`, `DeliveryState`.
- Domain services: outbox lease, acknowledge, fail and dead-letter transitions.
- Port implemented: `AuditSink`. Adapter: the file codec (`codec.rs`).
- Note: domain rules and file persistence share one crate. No shipped code consumes the outbox.

**Token ledger** (`context-ledger`)

- Aggregates: `UsageLedger` (receipts) and, separately, `BoundedTelemetry` (queue). Telemetry is a second
  concept that happens to share the crate and `LedgerError`.
- Value objects: `PriceSchedule`, `UsageReport`, `UsageReceipt`, `UsageStatus`, `TenantTotals`,
  `TelemetryEvent`, `OverflowPolicy`, `QueueStats`.
- Domain services: cost calculation (`token_cost`). Ports and adapters: none.
- **Dependants: none.** A search of Rust, TOML, Python, shell and workflow files found only the workspace
  member list and the crate's own test. Removing it is a scope decision outside this run.

**Output capture** (`python/nutcracker_ai/outputs/`)

- Aggregate (informal): one stored session file and its sidecars, guarded by `sessions.locked`.
- Value objects: refs, `CaptureResult`, `SavedOutput` in `processing.py`.
- Domain services: `processing.capture`, `formatting` (gist, delta, template), `parts` (chunked storage).
- Ports: capture takes a `make_ref` callable. Adapters: `runtime.NutcrackerRuntime`, `cli`, `mcp`.
- Not a DDD model: it is modules of functions over the file system, using `NutCracker` as storage.

**Claude Code plugin** (`nutcracker-claude-code/`; adapter only)

- No aggregates or domain value objects. Hook JSON and MCP payloads are interface data. Claude Code's
  hook and MCP interfaces are the inbound ports. `nc_hook.py` adapts hook JSON, `nc_mcp.py` adapts MCP
  over stdio, `nc_store.py` loads the outbound `outputs` API lazily with a source-checkout fallback, and
  `setup.py` installs the engine.
- Exceptions to "adapter only": `nc_hook.py` holds capture decisions (skipped tools, size thresholds, Bash
  wrapping), and `nc_mcp.py` implements restore/grep/search text separately from `outputs/mcp.py` and
  `outputs/runtime.py`. These stay separate.

**Evaluation** (`nutcracker-claude-code/ab/`, `nutcracker-claude-code/ab_results/`, `evals/`)

- Not a domain model. `ab/` is the plugin A/B harness with preregistrations; `ab_results/` is raw evidence and
  is treated as read-only data; `evals/` holds adversarial, retrieval and agent benchmarks.
- No aggregates, domain value objects or domain services. The harnesses adapt the plugin and engine
  entry points to benchmark runs and write JSON or JSONL evidence. Product entry points are the ports
  those harnesses consume.

**Release tooling** (`build.sh`, `tools/`, `tools/release_gate.py`, `.github/workflows/`, `.claude-plugin/`)

- No aggregates, domain value objects or domain services. Build and CI scripts invoke Cargo and maturin,
  package the plugin, and check manifest versions, evidence and artifacts through file-path contracts.

## 2. Crate layout

All 10 workspace members, checked against their manifests. Crate names do not change.

| Layer folder | Crate | Normal workspace dependencies today |
|---|---|---|
| `crates/domain/` | `context-domain` | none |
| `crates/domain/` | `context-planner` | `context-domain` |
| `crates/domain/` | `context-ledger` | none |
| `crates/application/` | `context-application` | `context-domain` |
| `crates/application/` | `context-manager` | `context-domain`, `context-application`, `context-planner`, `context-memory`, `context-audit` |
| `crates/application/` | `context-assembly` | `context-domain`, `context-auth`, `context-planner` |
| `crates/application/` | `context-auth` | `context-domain`, `context-application` |
| `crates/infrastructure/` | `context-memory` | `context-domain`, `context-application` |
| `crates/infrastructure/` | `context-audit` | `context-domain`, `context-application` |
| `crates/interfaces/` | `context-python` | `context-manager` |

### Paths that must change with the move

| File | What changes |
|---|---|
| `Cargo.toml` | the 10 `members` entries |
| crate `Cargo.toml` files with cross-layer dependencies | normal and dev `path=` values become `../../<layer>/<crate>` for cross-layer dependencies. Same-layer paths remain `../<crate>`. |
| `pyproject.toml` | `manifest-path = "crates/interfaces/context-python/Cargo.toml"` |
| `tools/release_gate.py` (about lines 36 and 67-68) | the `context-python` manifest path and the three sdist-required crate paths |
| `crates/context-manager/tests/memory.rs` (about line 344) | `../../tests/fixtures/compat_v03` gains one `../` |

Unaffected: `include_str!` in `context-manager/src/search/mod.rs` and `context-audit/tests/audit_contract.rs`
(relative inside the crate), the Python tests, and `Cargo.lock` content (verify after the move with an
`--offline` build). The workflows and `build.sh` run from the workspace root and name no crate folder.
Living documents with crate links need updating: root `README.md`, engine `README.md`, `CONTRIBUTING.md`,
`docs/contracts/canonicalization.md`. Historical records (`DESIGN.md`, `docs/implementation/*`,
`CHANGES-outcome-placeholders.md`, `PHASE1_HANDOFF.md`, `BASELINE.md`) stay as written.
After the move, check that the sdist still builds and passes `release_gate.py artifacts`.

## 3. Dependency rules

### Normal dependencies (`[dependencies]`, also build and target-specific ones)

| From \ to | domain | application | infrastructure | interfaces |
|---|---|---|---|---|
| domain | yes | no | no | no |
| application | yes | yes | no | no |
| infrastructure | yes | yes | no | no |
| interfaces | yes | yes | no | no |

`infrastructure -> infrastructure` is "no" because no such edge exists today. Cycles are never allowed
(Cargo enforces this for normal dependencies).

**Allow-list (exactly these two edges):**

1. `context-manager -> context-memory`
2. `context-manager -> context-audit`

The check must name these pairs, not relax the rule for the whole layer, and should also fail when an
allow-listed edge no longer exists, so the list cannot go stale. It must fail for a workspace crate that is
not in a known layer folder. External crates are out of scope.

Coverage of today's 15 normal workspace edges: planner→domain; application→domain; manager→domain,
manager→application, manager→planner; assembly→domain, assembly→auth, assembly→planner; auth→domain,
auth→application; memory→domain, memory→application; audit→domain, audit→application; python→manager.
All 15 are allowed by the table. The two others, manager→memory and manager→audit, are the allow-list.
That makes 17 edges in total, as in the section 2 table.

### Dev-dependencies

Checked separately and more loosely: tests may use any domain, application or infrastructure crate, but no
crate may depend on `context-python`. Today's workspace dev edges all satisfy this: `context-auth ->
context-memory`; `context-assembly -> context-memory, context-application`; `context-audit ->
context-memory`. (`context-domain`'s only dev-dependency, `serde_json`, is external.)

### Inverting the exception (described only; not part of this run)

The manager depends on concrete adapters in three places: `engine/store.rs` holds a `MemoryRepository`;
`ContextManager::new` creates one; `with_audit_file` opens `context_audit::AuditStore`. To invert:

1. Make `EntryStore` generic over, or boxed behind, a port that combines `ContextReadRepository` and
   `UnitOfWork` (a trait object needs `Send`, because the PyO3 class shares the manager behind a mutex).
2. Add a constructor that receives that port. The audit adapter is already behind `AuditSink`.
3. `ContextManager::new`, `with_audit_file` and `load` are public API and are used by the binding. They must
   keep their signatures, so something must still choose the default adapters. That needs a composition
   crate above the manager that offers the same API. Since inherent constructors cannot be added from
   another crate, this means a wrapper type or a changed import path and constructor for callers.
4. Keep the error mapping identical, including `Error::Storage("could not open the audit file")`.

Step 3 changes the public API, which is why the exception stays.

## 4. Split plans

General rules: move code with unchanged bodies; keep serde attributes and declaration order exactly; keep
doc comments with their items; new submodules are private and the parent re-exports with `pub use`, so every
public path stays identical. Prefer placing a type in a parent module (children can read its private fields)
over widening fields to `pub(crate)`. Use `pub(super)` only where a sibling needs access.

### 4.1 `context-manager/src/model.rs` → `model/`: split

| File | Contents |
|---|---|
| `model/mod.rs` | module doc, private `mod`s, `pub use` of every type below |
| `model/vocabulary.rs` | `Role`, `Kind`, `Trust` with `as_str` and `parse` (`Kind::parse` still rejects `summary`) |
| `model/policy.rs` | `Policy`, `ClearToolResults`, both `Default`s, `validate`, `available_input_tokens` |
| `model/focus.rs` | `Focus` |
| `model/entry.rs` | `NewEntry` and `new`, `EntryInfo` |
| `model/op.rs` | `Op` and `describe` |

`lib.rs` is unchanged: `mod model;` stays private and `crate::model::X` keeps resolving. All fields are
already `pub`, so no visibility changes.

### 4.2 `context-auth/src/lib.rs`: split

| File | Contents |
|---|---|
| `lib.rs` | crate doc, private `mod`s, `pub use` of everything public today |
| `error.rs` | `AccessError` and `code` |
| `handoff/mod.rs` | `VersionPin`, `HandoffRequest`, `HandoffReceipt` and its accessors, `MAX_GRANT_TTL_MS`, `MAX_LIVE_GRANTS` |
| `handoff/registry.rs` | `Grant`, `State`, `HandoffRegistry`, `destination_matches`, `validate_request` |
| `denial.rs` | `Denial`, `DenialSink`, `InMemoryDenialLog` |
| `reader.rs` | `ReadBasis`, `AuthorizedVersion`, `AuthorizedReader` |

Two compile-time guarantees must survive:

- `HandoffReceipt` keeps private fields and is defined in `handoff/mod.rs`. Only that module and its child
  `registry` can construct it. Do not make the fields `pub(crate)` and do not add a constructor.
- `AuthorizedVersion` is defined in the same module as `AuthorizedReader`, its only creator. Do not separate
  them and do not add a constructor.

Public paths are all at the crate root (`context_auth::X`) and stay there.

### 4.3 `context-ledger/src/lib.rs`: split

| File | Contents |
|---|---|
| `lib.rs` | crate doc, private `mod`s, `pub use` |
| `error.rs` | `LedgerError` and `code` (shared by both parts) |
| `usage.rs` | `PriceSchedule`, `UsageReport`, `UsageStatus`, `UsageReceipt` |
| `ledger.rs` | `UsageKey`, `LedgerState`, `UsageLedger`, `TenantTotals`, `DEFAULT_LEDGER_CAPACITY`, `token_cost` |
| `telemetry.rs` | `TelemetryEvent`, `OverflowPolicy`, `QueueStats`, `QueueState`, `BoundedTelemetry`, `safe_token` |

Leave `record` as one function: the order of its checks decides which error wins. The crate has no
dependants, so the split is for clarity only. It stays one crate.

### 4.4 `context-audit/src/lib.rs`: split

| File | Contents |
|---|---|
| `lib.rs` | crate doc, `mod`s, `pub use` |
| `error.rs` | `AuditError` |
| `record.rs` | `AuditEvent`, `AppendReceipt`, `DeliveryState`, `Delivery` |
| `snapshot.rs` | `Snapshot`, `composite` (visible to the parent and its children via `pub(super)`) |
| `store/mod.rs` | `Owned`, `AuditStore`, `open`, `change`, `persist`, `with`, `append`, `field_ok`, count and query methods |
| `store/outbox.rs` | second `impl AuditStore`: `lease`, `ack`, `fail`, `transition`, `requeue_dead_letter` |
| `sink.rs` | `impl AuditSink for AuditStore` |
| `codec.rs` | unchanged apart from its `use` line if needed |

`store/outbox.rs` is a child of `store`, so `change` stays private. Both `store` and `codec` use
`Snapshot` and its fields (`audit`, `outbox`, `keys` and `next_token`). Give them `pub(super)` visibility
from `snapshot.rs` and import the shared items from `snapshot` in the sibling modules. Keep
`Snapshot`, `AuditEvent` and `Delivery` field order: it defines the file bytes. The trait impl keeps calling
the inherent method explicitly as `AuditStore::append(self, ...)`. `persist` stays byte-for-byte the same,
including the known parent-directory defect.

### 4.5 `context-memory/src/repository.rs` → `repository/`: split

`context_memory::repository` is a **public** module (a `context-auth` test imports through it), so it stays,
and `AuditView` is reachable only as `context_memory::repository::AuditView`.

| File | Contents |
|---|---|
| `repository/mod.rs` | module doc, `State`, `StoredEvent`, `KeyScope`, `AuditView`, `MemoryRepository`, builders, `lock_state`, `audit_count`, `audit_events` |
| `repository/read.rs` | `impl ContextReadRepository` |
| `repository/transaction/mod.rs` | `TransactionStatus`, `Tx`, `ensure_writable`, `key_scope`, `impl UnitOfWork`, `impl ContextTransaction` (including `commit`), `MAX_KEY_LEN`, `MAX_DIGEST_LEN` |
| `repository/transaction/validation.rs` | `validate_shape`, `authorize`, `validate_commit` (an `impl Tx` block), `safe_action` |

`validation` is a child of `transaction`, so it sees `Tx`'s private fields; the two methods and `safe_action`
that the parent calls become `pub(super)`. `commit` stays one function: replay check, shape check, lock, key
re-check, validation, durable audit, then infallible publication. Acquire the lock after checking shape
and reservation status, and hold it from the key re-check through publication.

### 4.6 `ContextManager` state (`engine/mod.rs`)

**Group: `call_ids` + `result_ids` → `ToolPairRegistry`** in `engine/tool_pairs.rs`, one field `tool_pairs`.

- Private fields `calls` and `results`; methods `is_taken(kind, id) -> bool` and `register(kind, id)`.
  `ToolCall` selects `calls`, any other kind selects `results`, as now. Only tool calls and tool results can
  carry an id at this point, because `apply_add` rejects the others earlier.
- Keep the order in `apply_add`: check for a duplicate, then `store.insert`, then register. A failed insert
  must not reserve the id.
- It does not take over partner resolution; `resolve_visibility` keeps building that from the slots.

**Group: `cleared` + `last_build` → `BuildMemory`** in `engine/build/memory.rs`, one field `build_memory`.
Both live as long as the engine, are absent from the saved session and survive `set_policy`. Sticky
clearing affects subsequent prompts, and the previous prefix digests only measure reuse in the report.

Their update points differ and must not be unified. There is no common "commit" or "reset" method.

- `cleared` is added to in the clearing phase, only when clearing is applied. It therefore keeps those ids
  even when a later phase fails the build. Degrade inserts only into the per-build `Clearing.ids`.
- `last_build` is read and replaced during assembly, after all rendering has succeeded. A build that fails
  earlier leaves it as it was.

Suggested methods: `cleared_ids()` (iterate), `mark_cleared(id)`, and
`replace_prefix(digests) -> (reused_items, reused_tokens)`.

**Leave `eff_sup` as its own field.** It is not build history: every build overwrites it in
`resolve_visibility`, before anything reads it, and it is only a per-build input to cost, rendering and
relevance. Putting it with the other two would suggest it survives meaningfully between builds. Moving it
into `Visibility` would be the cleaner design, but it changes the signatures of `full_cost`, `render` and
their callers; leave that for a separate change.

**Leave** `policy`, `store`, `slots`, `journal` and `index`: each is already one concept. Leave
`Slot::cleared_memo` too; its reset in `set_policy` (and missing reset in `correct`, a listed bug) is behaviour.

### 4.7 Python collaborators in place of private access (`_engine/enrichment.py`)

Today `sync_keys` and `sync_embeddings` take the `NutCracker` and read or write `_key_extractor`, `_keyed`,
`_core`, `_embedder`, `_embed_retry_at`, `_embedded`, `_embed_batch`, `_chunks` and `_warn_embedder`.
Replace them with two classes that own that state. Keeping both in `enrichment.py` is enough.

```text
KeyEnricher(extractor)
  mark_keyed(entry_id)
  sync(max_entries, batch, *, entries, restore, add_keys) -> int

EmbeddingIndex(embedder, chunk_chars, max_chunks, batch)
  enabled                     # embedder is not None
  invalidate(entry_id)        # discard from the embedded set
  sync(max_entries, *, entry_count, get, restore, chunks, set_vectors) -> int
  embed_query(query, *, sync) -> Optional[list[float]]
  warn(exc, *, stacklevel=4)  # also sets the 30 s retry time
```

`NutCracker` holds `self._enrich_keys` and `self._embeddings` and delegates. Required behaviour:

- **Never capture `self._core` or a method bound to it in a collaborator.** `load()` replaces `self._core`.
  Pass `add_keys` and `set_vectors` as callables that look up `self._core` when called, through
  `core_gateway.call` as now.
- Pass `self.entries`, `self.restore`, `self.get` and `self.sync_embeddings` at call time so subclass
  overrides keep working. Pass `entry_count=lambda: len(self)` and evaluate it after the early return for
  a disabled embedder or active cooldown. Pass `self._chunks` as a callback to preserve the existing
  chunking dispatch, with the facade's default implementation delegating to the collaborator.
- `KeyEnricher.sync` writes through the **core** `add_keys`, not the public `NutCracker.add_keys`: the public
  method also invalidates embeddings, and the current sync path does not.
- Public `add_keys` marks the id as keyed and invalidates its vectors, after the core call succeeds.
  `correct` invalidates only, after the core call succeeds.
- Warning locations depend on frame counts. Keep exactly one frame per level:
  - key failure, `stacklevel=3`: `KeyEnricher.sync` called directly by `NutCracker.sync_keys`;
  - embedding batch failure, `stacklevel=5`: `warn` ← local `flush` ← `EmbeddingIndex.sync` ←
    `NutCracker.sync_embeddings`;
  - query failure, default `stacklevel=4`: `warn` ← `EmbeddingIndex.embed_query` ← `NutCracker.search`.
    So `search` calls `embed_query` directly and the `_embed_query` and `_warn_embedder` helpers are
    removed. The chunking callback returns before the warning sites and adds no warning frame.
- Keep the constructor clamps (chunk ≥ 200, max chunks ≥ 1, batch ≥ 1), the retry check order, and which ids
  are marked embedded (summaries and quarantined entries included). Keep the `sync_keys` batch handling as it
  is, even for `batch <= 0`.
- In `embed_query`, check the cooldown first, then call `sync()`, then try the query embedder. A batch
  failure during `sync()` can set the cooldown, and the current call still attempts the query embedding.
- `sample_chunks` stays a module function.
- Before the move, check that tests pin the file and line of all three warnings; add them if they do not.

**Leave:** `aio.AsyncNutCracker` reads `_spec` and `_sample_texts` from its sync twin. This is access between
two facades of one object, outside the enrichment concern; changing it adds surface for no gain.

### 4.8 Other large files: leave

| File | Reason |
|---|---|
| `context-manager/src/view.rs` | One concept: the view result model and its text report. |
| `context-planner/src/planner.rs`, `lib.rs` | One algorithm and its small types; the planner/lib split already exists. |
| `context-assembly` | Already a facade plus `authorized.rs`. |
| `context-application/src/ports.rs` | One cohesive set of ports and their types; splitting adds files, not clarity. |
| `context-domain` | Already one file per concept. |
| `context-python/src/lib.rs` | Thin binding. A wire/core split is possible but touches the packaging-critical crate and `release_gate.py` requires this file path. |
| `context-manager/src/engine/*`, `search/*`, `redundancy.rs`, `tokens.rs`, `tokenizer.rs`, `tail_metrics.rs` | Already split by concern or single-purpose. Do not reorder build phases or floating-point work. |
| `python/nutcracker_ai/engine.py` | The public facade. It is long mainly because of its public methods and their docstrings. |
| `python/nutcracker_ai/types.py`, `providers.py`, `diagnostics.py` | Public modules; splitting would only add re-export shims. |

## 5. What stays put, and why

| Stays | Reason |
|---|---|
| Public Python modules: `nutcracker_ai.types`, `providers`, `engine`, `aio`, `errors`, `profiles`, `counters`, `diagnostics`, `signals`, `summarizers`, `extractors`, `reading`, `timeparse`, `tail_metrics`, `integrations/*` | Users import them by path. `engine.py` also remains the home of `NutCracker` and `ContextEngine`. |
| `python/nutcracker_ai/outputs/` (location, module names and `store.py` re-exports) | See below. Also the `nutcracker` console script points at `nutcracker_ai.outputs.cli:main`, and `setup.py` probes `outputs.processing` and `outputs.store`. |
| `python/nutcracker_ai/_engine/` | Already the private home of the facade's helpers. |
| Plugin layout: `.claude-plugin/plugin.json`, `commands/`, `hooks/hooks.json`, `.mcp.json`, `scripts/` | Claude Code finds the manifest, commands, hooks and MCP config at these places, and the configs refer to the scripts. |
| Repository `.claude-plugin/marketplace.json` and the folder name `nutcracker-claude-code/` | Marketplace, packaging, release checks and the zip layout use them. |
| `nutcracker-claude-code/engine_patch/` | `setup.py`, `build.sh` and plugin tests find the bundled wheel there. |
| `extras/variant_with_agent/` and its script copies | `nc_hook.py`, `nc_store.py` and `nc_mcp.py` must stay byte-identical to `scripts/` (`tools/check_release.py` enforces it). `setup.py` is identical today but not enforced; keep it so. The variant must be installable on its own, so the copies are not replaced by imports or links. |
| `nc_mcp.py` and `outputs/mcp.py` as separate servers | Different tool lists and transports (no-SDK server versus SDK server). |
| `nutcracker-claude-code/ab/`, `ab_results/` | `tools/evidence.py` and `tools/make_proof_pdf.py` read `ab_results/`; its content is evidence. |
| `docs/evidence/EVIDENCE.md`, `docs/presentations/plugin-v*/` | Output paths of `tools/evidence.py` and `tools/make_proof_pdf.py`. |
| `nutcracker-engine-src/docs/evidence/` | `release_gate.py source` requires `adversarial_results.json`; `evals/adversarial.py` and the live tests write here by default. |
| `evals/`, `python/tests/`, `tests/fixtures/` | `engine-release.yml` copies these three paths; evals and tests compute paths from their depth. |
| `schemas/`, `tools/` (both), `build.sh`, `pyproject.toml`, `Cargo.toml` | Named by build, CI and release. |

### The source-checkout fallback in `nc_store.py`

If `nutcracker_ai.outputs` cannot be imported (an older installed wheel), `nc_store.load` walks up its parents
for `nutcracker-engine-src/python/nutcracker_ai/outputs/`, puts that `nutcracker_ai` folder first on
`sys.path`, and imports `outputs` as a **top-level** package. So:

- `outputs/` keeps its exact location;
- imports between modules in `outputs/` stay single-dot relative (`from . import store`);
- no `from ..` import may be added there, because `outputs` has no parent package in this mode;
- imports of the engine stay absolute and lazy (`from nutcracker_ai import ...` inside functions, as in
  `sessions.py` and `parts.py`), so they resolve to the installed engine and do not run at import time;
- no `outputs` module may depend on `_engine/` or another sibling through a relative path;
- `store.py` keeps all current re-exports, including the underscore names, because `nc_store.__getattr__`
  forwards to it;
- adding a module to `nutcracker_ai/` must not shadow a top-level name that the plugin imports, since that
  folder is placed at the front of `sys.path` in this mode.

## Step guidance

- Steps 6–10 map to: section 2 (layer folders), section 3 (dependency check), sections 4.1 and 4.6 (manager
  model and state), sections 4.2–4.5 (single-file crates) and section 4.7 (Python).
- Test each move against `BASELINE.md`. Its Python rerun notes record the earlier environment's limitations.
- Use a fresh `TMPDIR` for each Rust test run. The audit suites use paths based on the process ID and a
  per-process counter, so a reused PID can reopen files from an earlier run in a shared temporary directory.
