# Nutcracker architecture

This describes the working tree after the DDD/OOP restructure. Known defects and open decisions are in the
[system review](review/SYSTEM_REVIEW.md). The design rationale, glossary, split plans and the list of things that
deliberately did not move are in [TARGET_STRUCTURE.md](refactoring/TARGET_STRUCTURE.md). That file is the plan
written before the moves. This one describes the result.

## 1. System at a glance

| Part | Location | Role |
|---|---|---|
| Rust engine | `nutcracker-engine-src/crates/` | stores history and computes the view sent to a model |
| Python package `nutcracker_ai` | `nutcracker-engine-src/python/` | public API, provider adapters, integrations, output capture |
| Claude Code plugin | `nutcracker-claude-code/` | hooks and MCP adapter over output capture |
| Evaluation | `nutcracker-claude-code/ab/`, `ab_results/`, `nutcracker-engine-src/evals/` | A/B harness, raw evidence, engine benchmarks |
| Build and release | `build.sh`, `tools/`, `nutcracker-engine-src/tools/`, `.github/workflows/`, `.claude-plugin/` | build, gates, packaging, publishing |

Main runtime path:

```text
Claude Code -> hooks, MCP -> plugin scripts -> nutcracker_ai.outputs -> NutCracker -> _core (PyO3) -> ContextManager
Python application ------------------------> NutCracker / AsyncNutCracker / NutcrackerRuntime
```

## 2. Bounded contexts

| Context | Code | Consistency boundary | On a shipped path |
|---|---|---|---|
| Context window management (core) | `context-manager`, `context-planner` | `ContextManager` | yes |
| Context records and versioning | `context-domain`, `context-application`, `context-memory` | item, version chain and head, checked at repository commit | yes |
| Audit | `context-audit` | `AuditStore` snapshot | yes, when an audit file is configured; no shipped code consumes the outbox |
| Authorization and handoff | `context-auth`, `context-assembly` | `HandoffRegistry` grant state | no |
| Token ledger and telemetry | `context-ledger` | `UsageLedger`; separately `BoundedTelemetry` | no |
| Output capture | `nutcracker_ai/outputs/` | one session file and its sidecars; informal, see the system review for gaps | yes |
| Claude Code plugin | `nutcracker-claude-code/scripts/` | none; adapter with some capture and retrieval policy | yes |
| Evaluation and release tooling | scripts | none; not domain models | development only |

### Limits of the DDD fit

The restructure organised code without changing behaviour. These remain true:

- `context-domain` has the item, version and head model, but the product rules (trust, taint, tool pairs,
  summaries, clearing, budget) act on the private `Slot` in `context-manager`.
- `context-manager` sits in the application layer and also holds core domain logic.
- Some domain types (`Policy`, `Op`, `Focus`, `EntryInfo`) are also serialized formats. There is no DTO layer.
- `ContextManager` uses `impl` blocks across many files. `EntryStore` owns repository access,
  `ToolPairRegistry` tracks tool-pair IDs, and `BuildMemory` owns cross-build state.
- Some layer labels are approximate: `context-ledger` holds in-memory stores, `context-application` also has
  clock implementations, and `context-auth` has an in-memory denial log.
- The Python package is not layered like the Rust workspace.

## 3. Rust workspace

```text
crates/
  domain/          context-domain, context-planner, context-ledger
  application/     context-application, context-manager, context-auth, context-assembly
  infrastructure/  context-memory, context-audit
  interfaces/      context-python
```

| Crate | Responsibility | Normal workspace dependencies |
|---|---|---|
| `context-domain` | ids, scope and actors, digests, item/version/head, events | none |
| `context-planner` | deterministic selection of candidates under a budget | domain |
| `context-ledger` | usage receipts and bounded telemetry | none |
| `context-application` | repository, unit-of-work, audit-sink and clock ports | domain |
| `context-manager` | the engine | domain, application, planner, memory, audit |
| `context-auth` | handoff grants and authorized reads | domain, application |
| `context-assembly` | planning over authorized reads | domain, auth, planner |
| `context-memory` | in-memory repository with atomic commit | domain, application |
| `context-audit` | durable audit file and outbox | domain, application |
| `context-python` | PyO3 binding (`nutcracker_ai._core`) | manager |

The wheel contains what `context-python` reaches: manager, domain, planner, application, memory and audit.

### Dependency rules

[`tools/check_architecture.py`](../nutcracker-engine-src/tools/check_architecture.py) enforces these. CI runs it in
the `engine-rust` job. `build.sh` does not.

| From | May depend on (normal and build) |
|---|---|
| domain | domain |
| application | domain, application |
| infrastructure | domain, application |
| interfaces | domain, application |

- Exactly two exceptions: `context-manager -> context-memory` and `context-manager -> context-audit`. The check
  fails if either edge disappears, so the list cannot go stale.
- Dev-dependencies may use domain, application and infrastructure crates, but not interfaces.
- Every workspace member must be at `crates/<layer>/<crate>`.
- Only workspace edges are checked. External crates and module-level dependencies are not.

The exceptions exist because `ContextManager::new` and `with_audit_file` build the default adapters, and both are
public API. Removing them needs a composition crate and a change visible to callers
([TARGET_STRUCTURE.md, section 3](refactoring/TARGET_STRUCTURE.md#3-dependency-rules)).

### Inside `context-manager`

| Module | Responsibility |
|---|---|
| `model/` | vocabulary (`Role`, `Kind`, `Trust`), `Policy`, `Focus`, entry inputs and info, `Op` |
| `engine/mod.rs` | `ContextManager` and its state |
| `engine/commands.rs` | public mutations |
| `engine/apply/` | validation and state change for each `Op` |
| `engine/build/` | the view pipeline; `memory.rs` holds cross-build state |
| `engine/store.rs` | `EntryStore`, the wrapper over `MemoryRepository` |
| `engine/tool_pairs.rs` | `ToolPairRegistry`: taken tool call and result ids |
| `engine/session.rs` | save and load |
| `engine/render.rs`, `selection.rs`, `lookup.rs`, `read.rs` | rendering and cost, planner and fast path, search facade, reads |
| `search/` | tokenizing, lexical and vector index, link graph, ranking, relevance, snippets |
| `view.rs`, `redundancy.rs`, `tokens.rs`, `tokenizer.rs`, `tail_metrics.rs` | result model and single-purpose services |

`ContextManager` state:

| Field | Meaning | In a saved session |
|---|---|---|
| `policy` | build settings | yes |
| `journal` | accepted `Op`s in order | yes |
| `slots`, `store` | per-entry state and content | rebuilt by replay |
| `tool_pairs` | taken call and result ids | rebuilt by replay |
| `index` | search index | lexical part rebuilt; external vectors are not saved |
| `build_memory` | sticky clearing and previous prefix digests | no |
| `eff_sup` | effective supersession for the current build | no; recomputed each build |

### Write flow

Content changes made through the journal go through `apply(Op)`: `Add`, `Correct`, `Quarantine`, `Release`,
`Pin`, `Unpin`, `Supersede`, `AddKeys`, `Compact`. The operation is validated and applied, the search index is
updated where needed, and the `Op` is appended to the journal. `load` replays the journal through the same path.
Policy changes, vector updates and build bookkeeping do not go through `apply`.

Content writes use one repository transaction. With an audit file, the audit append happens before the
repository publishes the commit. Metadata changes (pin, quarantine, release, supersede, search keys) are only in
the journal and have no durable audit record. For an audited reload, the engine first replays the
journal in memory, then appends one session-loaded event and attaches the audit store.
Pass the audit path again on each load. Closing audit releases the lock and causes subsequent
audited writes on that engine to fail. See the [security contract](../nutcracker-engine-src/docs/contracts/security.md)
for recovery and checksum semantics.

### Build flow

`build_with` runs, in order:

1. `resolve_visibility`: quarantine and taint, summary coverage, de-duplication, tool pairs, effective supersession.
2. `required_entries`: pinned and recent entries.
3. `focus_relevance`: scores, when a task or query is given.
4. `clear_tool_results`: normal clearing.
5. `select_units`: fit to the budget, degrading required tool entries for this build only if needed.
6. `assemble_view`: render and report.

The two pieces of cross-build state update at different points, and there is no common commit:

- Sticky clearing is recorded in step 4 and stays even if a later phase fails.
- The previous prefix is replaced in step 6, only after all selected items render.

Degradation clears entries in a build-local set only.

## 4. Python package

| Part | Responsibility |
|---|---|
| `engine.py` (`NutCracker`, `ContextEngine`) | public facade |
| `aio.py` (`AsyncNutCracker`) | async facade over the sync one; it shares mutable policy (see the system review) |
| `_engine/` | private helpers: core gateway, ingest, tokens, config, budget, alerts, view diagnostics, compaction, model tools, persistence, enrichment |
| `providers.py`, `integrations/` | provider request shapes and third-party bridges |
| `types.py`, `errors.py`, `profiles.py` and the other public modules | published types and utilities |
| `outputs/` | tool-output capture, storage and restore |

Facade calls to the native object mostly go through `_engine/core_gateway.py`, which translates errors.
`tokens.py` and `persistence.py` also import `_core` directly.

### Enrichment collaborators

`_engine/enrichment.py` has two classes that own the state the facade used to expose:

- `KeyEnricher`: the extractor and the set of entries already keyed.
- `EmbeddingIndex`: the embedder, chunk and batch limits, the set of entries already embedded and the retry time.

`NutCracker` passes narrow callbacks at call time. Keep these properties when changing them:

- Do not store `_core` or a method bound to it. `load()` replaces the object.
- Pass facade methods at call time so subclass overrides still apply.
- Warning locations depend on `stacklevel` and the number of frames. Tests pin the three user-facing ones.

### Output capture

| Module | Responsibility |
|---|---|
| `processing.py` | capture one output under the session lock |
| `formatting.py` | gist, delta and replacement text |
| `parts.py` | split large outputs and restore them with checks |
| `sessions.py` | paths, locks, engine load, pruning |
| `store.py` | compatibility re-exports of the three modules above |
| `runtime.py` (`NutcrackerRuntime`) | scoped capture, restore, grep and search |
| `cli.py`, `mcp.py` | `nutcracker mcp` command and SDK-based MCP server |

`outputs/` must keep its location and use only single-dot relative imports between its modules. When the
installed engine lacks it, the plugin loads it from a source checkout as a top-level package. Imports of the
engine stay absolute and lazy.

Storage under `NUTCRACKER_HOME`: the plugin uses `claude-code/<session id>.json`; `NutcrackerRuntime` uses
`outputs/<scope hash>.json`. Each has sidecar files.

## 5. Claude Code plugin

| File | Role |
|---|---|
| `hooks/hooks.json` | `SessionStart`, `PreToolUse` (Bash) and `PostToolUse` |
| `scripts/run.sh` | chooses the Python interpreter |
| `scripts/nc_hook.py` | hook adapter: what to skip, size thresholds, Bash wrapping |
| `scripts/nc_mcp.py` | stdio MCP server without the SDK: `restore_context`, `grep_context`, `search_context` |
| `scripts/nc_store.py` | lazy loader for `nutcracker_ai.outputs`, with the source fallback |
| `scripts/setup.py` | installs the engine, using the wheel in `engine_patch/` as a candidate |

Both MCP servers use stdio. The plugin implements JSON-RPC directly, while the Python package uses FastMCP
and adds `store_context` for explicit capture. Their retrieval rules also differ.
`extras/variant_with_agent/` has its own copies of the scripts so it installs alone.
`tools/check_release.py` compares only `nc_hook.py`, `nc_store.py` and `nc_mcp.py`.

## 6. Compatibility contracts

A structural change must keep these:

- public Rust paths and signatures, public Python modules and signatures, MCP tool lists, CLI;
- error codes and strings, and which error wins; warning text, category and location;
- serde field order for persisted or transmitted types, including `Policy`, `ClearToolResults`, `Op`, the audit
  `Snapshot` and the PyO3 view;
- digest labels and field order; session format `context-engine.session.v1`; audit format `ctxaudit.v2`;
- storage paths and sidecar names;
- crate, library and wheel names.

A session round trip restores the policy and logical history. Item and version UUIDs are new, and sticky clearing,
prefix history and external vectors are not restored.

## 7. Where to make a change

| Change | Place | Check |
|---|---|---|
| A new rule on history | `engine/apply/`, so live use and replay agree | manager tests; session fixtures |
| Build behaviour | the matching phase in `engine/build/` | view fixture and failed-build retry tests |
| A new storage backend | implement the ports; note `EntryStore` still names `MemoryRepository` | repository contract tests |
| A new Rust crate | a layer folder under `crates/` and the workspace members | `check_architecture.py` |
| Provider or framework support | `providers.py` or `integrations/` | Python tests |
| Capture or restore behaviour | `outputs/` | plugin and runtime tests; the bundled wheel must be rebuilt |
| Trust, wrapping, taint, quarantine | engine, plus a case in `evals/adversarial.py` or the manager tests | adversarial evaluation |

## 8. Build, release and evidence flows

| Flow | Entry point | What it produces or checks |
|---|---|---|
| Local build | [`build.sh`](../build.sh) | Runs engine tests, builds and tests a wheel, can update the bundled wheel, then checks versions and evidence, tests the plugin and optionally packages it. |
| Pull requests and pushes to main | [CI](../.github/workflows/ci.yml) | Runs repository checks, Rust linting and tests, the dependency check, installed-wheel Python tests and adversarial evaluation, and plugin tests in separate jobs. |
| Plugin release | [Plugin release workflow](../.github/workflows/plugin-release.yml) | On a plugin tag, tests a fresh engine build and publishes a plugin ZIP that includes the committed wheel. Marketplace installs use the repository folder referenced by the marketplace manifest. |
| Engine release | [Engine release workflow](../.github/workflows/engine-release.yml) | Builds platform wheels and an sdist, validates artifacts and tests installed wheels before the PyPI publish job on engine tags. |
| A/B evidence | [A/B harness](../nutcracker-claude-code/ab/) | Records session results, pairs valid runs and generates summaries. Selected runs are copied into `ab_results/` for the evidence index. |

The [process review](review/processes.md) traces each flow and uses the flat crate paths from before the move.
