# DDD / OOP refactoring plan (behaviour unchanged)

The planned module moves are implemented in the working tree. The design notes below
refer to the original layout and record the constraints that guided the moves.

- The Rust manager separates the entry store, operation handlers, build phases, retrieval,
  rendering and session codec. The pure planner lives in `context-planner`, and the
  `context-assembly` facade preserves its existing exports and authorized entry point.
- The Python facades delegate to `nutcracker_ai._engine`. Output storage separates session
  lifecycle, chunked entries and formatting behind the existing `outputs.store` imports.
- The release checks cover both plugin manifests and the evidence index. Local and CI
  packaging share a script, and CI tests the built wheel with its required fixtures.
  The plugin can install or replace the bundled engine in an isolated virtual environment.
- Regression checks pin session bytes for every operation, plain and focused views, all
  16 search channel masks, the assembly manifest digest, and audit v2 snapshot bytes.
  Invalid mixed-dimension vector batches now fail before changing the index.

Other defects listed below remain separate from the module moves.

## Rules

1. The starting point is the current working tree, including `nutcracker_ai/outputs/`.
2. A refactor commit never fixes a bug. Fixes get their own commits.
3. No move starts without a passing test baseline and tests that pin the behaviour being moved.
4. Public APIs, error strings, serialized field order, digests and storage paths stay the same.

## Phase 0: make a valid baseline

Confirmed by re-reading the source:

| ID | Problem | Where |
|---|---|---|
| B1 | Hooks crash on import when the engine is missing or has no `outputs` package, before the fail-open handling. Assumes no sibling engine source folder. | `scripts/nc_store.py:5-14`, `scripts/nc_hook.py:18-19` |
| B3 | `check_release.py` will report errors: extras plugin is 0.7.0, plugin is 0.8.0, and the changelog has no 0.8.0 section. | `tools/check_release.py:28-31` |

From review, not re-checked: **B2**, setup only checks `import nutcracker_ai`, and the engine
version is still 0.4.0, so an old engine without `outputs` can be accepted (`scripts/setup.py:28-36`).

Also: `outputs/` and `test_output_runtime.py` are untracked. `git commit -a` would leave them out.

Then run and record:

```sh
cd nutcracker-engine-src
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --exclude context-python --no-fail-fast
cd .. && ./build.sh --no-zip     # wheel, engine tests, release checks, plugin tests
```

`build.sh` installs into `~/.nutcracker-venv`, installs packages from the network, and can replace
the wheel in `engine_patch/`.

## Phase 1: pin behaviour with tests

- Exact saved session JSON for every `Op` variant, and a checksum mismatch.
- A golden script of changes plus plain and focused builds: full `View` JSON and `explain()`.
  Include compact, correct, pin, degrade, outcome hints, a failed build, and `set_policy`.
- `search_with` output for every channel mask, with scores, stats and vectors.
- Golden assembly manifest digest and golden v2 audit file bytes.
- Tables of error codes, messages, and which error wins.
- Python: public API and signatures, both MCP tool lists, hook JSON, gist and delta text,
  sidecar files and refs.
- A plugin test that runs from a copy of the plugin folder only (catches B1).

## Phase 2: Rust, `context-manager`

`engine.rs` becomes `engine/`. Child modules can read private fields, so the public API does not widen.

| Module | Contents |
|---|---|
| `dto` | `SearchHit`, `TokenizerSpec`, `BatchError`, `VersionInfo` |
| `slot` | `Slot` entity and its conversion to `EntryInfo` |
| `store` | `EntryStore`: repository, actor and scope |
| `commands` | public mutating methods |
| `apply/` | one dispatcher, one handler per operation, one journal push |
| `session` | save and load codec |
| `render`, `text`, `selection` | costs, placeholders, pure helpers |
| `build/` | visibility, required, relevance, clearing, units, select, assemble, report |

`search.rs` becomes `search/`: `tokenize`, `lexical`, `vectors`, `expand`, `ranking`,
`relevance`, `coverage`, `links`, `snippet`.

Order: pure helpers; whole `impl` blocks with unchanged bodies; `Slot` and renderer; search;
`EntryStore` and `apply`; `build_with` from its last phase back to its first.

Traps: build phase order is behaviour; `eff_sup`, `cleared` and `last_build` change at specific
points, including on failed builds; do not reorder float additions or map insertions in search;
`Op` field order affects the session checksum.

## Phase 3: Rust, other crates

- Move `AuthorizedCandidate` / `plan_authorized` so the pure planner no longer depends on auth.
  This changes an import path, so decide first.
- Move `locate` from the Python binding into the manager.
- `context-auth` is unused at runtime and `context-ledger` has no dependants. Removing them is a
  scope decision, not part of this refactor.

## Phase 4: Python

Keep `engine.py` as a thin `NutCracker` facade. The domain rules stay in Rust.
New internal modules under `_engine/`: `core_gateway`, `ingest`, `config`, `tokens`,
`enrichment`, `model_tools`, `compaction`, `view_service`, `alerts`, `budget`, `persistence`.

Order: pure code; gateway and persistence; model tools; config and tokens; enrichment;
compaction; view service; shared sync/async budget logic. Then split `outputs/store.py` and keep
its re-exports, because `nc_store.__getattr__` depends on them.

Traps: `load()` replaces `self._core`; `add_keys` and `correct` update enrichment state; moving
warnings changes what `stacklevel` points to; async and sync Google tool handling differ; keep
the two MCP servers separate; keep the extras script copies identical.

## Bugs to fix separately

Re-checked in source:

- Cleared-cost memo is not reset by `correct`, only by `set_policy` (`engine.rs:222`, `:1233-1241`).
- An untrusted outcome hint is left unwrapped when the gist is empty; wrapping tests only `gist`
  (`engine.rs:1209-1216`). That such input yields an empty gist is from review. Security relevant.
- Fixed during implementation: `set_vectors` validates the entire first batch against a
  single dimension before it changes the index (`search/vectors.rs`).
- A bare audit file name gives an empty parent; `File::open("")` fails after the rename, so each
  write reports failure (`context-audit/src/lib.rs:102`, `:159`).

From review, not re-checked (highest first):

- Audit dedup is per (tenant, key), repository keys are per principal: a commit can be published
  without an audit record. `ContextManager` appears unaffected.
- Possibly: audited writes fail on Windows because a directory is opened with `File::open`.
- The degrade path ignores `exclude_tools` and `clear_inputs=false`.
- Focused builds can drop a summary while its originals stay covered.
- Pinning a covered entry has no effect; `keep_recent_max_tokens` counts pairs twice.
- Gemini token counting omits the system instruction, so budgets are undercounted.
- Async `tools=` is silently ignored for Google.
- Runtime restore before any capture raises `FileNotFoundError`, not `LookupError`.
- Search hits on split output return only the chunk ref (runtime and plugin MCP).
- `tools/bump_version.py` misses the `context-python` Cargo version.
- `engine-release.yml` copies only the tests, but some need files outside that folder.
- `build.sh` can package the plugin's `.venv` into the zip.
