# Restructure regression review (step 11)

Steps 6-10 and the step 14 tests were compared with
`nutcracker-engine-src/target/pre-restructure/source.tar.gz` (SHA-256 matches `BASELINE.md`). The earlier
splits that the snapshot already contains were then compared with Git HEAD (see "Earlier splits against Git
HEAD").

## Verdict

No behaviour regression found in either comparison. R1 is fixed. At the time of step 11 the bundled plugin wheel
was stale, because `maturin build` was denied.

**Step 13 update:** the wheel was rebuilt and the restored artifact gate was run; it fails only on the
`context-assembly` omission. The wheel, R2, "Checks run in this step" and "Commands that need `/allow`" text
below is the step 11 record. For current results, see the
[consolidated system review](SYSTEM_REVIEW.md#5-verification-record).

## Findings

### R1 - Fixed: the release artifact gate had been weakened

`nutcracker-engine-src/tools/release_gate.py:67-69`. The `context-assembly` requirement is restored under its
new path and the comment is removed. `release_gate.py artifacts` is now expected to **fail** on an sdist: a
known, unfixed release-gate bug that predates the restructure (see "Independent verification"). The restored
gate was not run against an sdist here. The original finding follows.

- The snapshot requires `crates/context-manager/Cargo.toml`, `crates/context-assembly/Cargo.toml` and
  `crates/context-python/src/lib.rs` in the sdist. The current file **drops the `context-assembly` entry** and
  adds the comment "maturin omits the rest". Only the other two paths were moved to the new layout.
- This breaks the run's instruction not to weaken the check. It also contradicts the step 6 report, which says
  the gate still requires `context-assembly`.
- Effect: an sdist without `context-assembly` can now pass a gate that previously required that crate.
- **Does the original failure predate the restructure? Yes, by inference from the manifests.** In the snapshot,
  `context-python` depends only on `context-manager`, whose dependencies are domain, application, memory,
  planner and audit. `context-assembly` is outside that set, and step 6 observed that maturin leaves it out.
  Building an sdist from the snapshot needs approval, so this was not reproduced.
- Fix for step 13: add `"crates/application/context-assembly/Cargo.toml"` back to the required list and remove
  the comment. Then report `release_gate.py artifacts` as **failing**: a known, unfixed release-gate bug that
  the restructure did not cause.
- `release_gate.py source` passes either way, so it does not detect this.

### R2 - Verification gap: Python tests can silently run the old package

- `python/nutcracker_ai/` has no `_core` binary. The test venv has a non-editable install built at 21:45,
  before steps 6-10. Its `_engine/enrichment.py` still defines the old `sync_keys` and `sync_embeddings`
  functions.
- `python/tests` has no setup that puts `python/` on `sys.path`. A plain venv pytest run therefore imports
  that old install, so neither the new Python code nor the restructured native build is tested.
- The edited warning tests are also valid against the old code, so passing does not tell the two apart.
- Step 10 reports 159 passes "using the existing native extension". How it selected the Python sources is not
  recorded. Treat the result as unverified.
- Required in step 13: build a wheel from the current tree, install it with `--force-reinstall`, check that the
  installed `enrichment.py` defines `KeyEnricher`, and only then run the engine and plugin suites. Both
  `maturin build` and the venv pytest command were denied in this step and need `/allow`.

### R3 - Minor: one internal warning location moved

When the embedding batch fails during the sync that `search()` triggers, the warning resolves to the caller
of `sync_embeddings` (`stacklevel=4` at HEAD, `5` now, for one extra frame). That was `NutCracker._embed_query`
in `engine.py`; it is now `EmbeddingIndex.embed_query` in `_engine/enrichment.py` (line 108). Both are library
frames, not user code.
Only a warning filter keyed on the module or line would notice. The three pinned user-facing locations keep
the same frame counts (checked by reading). Pointing this fourth path at user code would be a behaviour change,
so leave it. Not blocking.

### R4 - Trivial

The auth split dropped a section banner comment ("Authorized read facade"). The audit crate doc has a reworded
link line.

## What was compared

| Area | Result |
|---|---|
| `context-domain`, `context-planner` | identical to the snapshot |
| `context-application`, `context-assembly`, `context-python` | only `path=` values in manifests differ |
| Auth, ledger, audit and memory tests and manifests | tests identical; manifests differ only in `path=` |
| Splits of the manager model, auth, ledger, audit and memory repository | 150 functions and types, with attributes and doc comments, found unchanged apart from added `pub(super)`. A line comparison that ignores `use` and `mod` lines shows only comments and two new `impl` wrapper lines |
| Visibility | new `pub(super)` only in audit and memory, as planned; `HandoffReceipt` and `AuthorizedVersion` gain no constructor or wider fields |
| `ToolPairRegistry`, `BuildMemory` | same check, insert and register order; same separate update points for clearing and prefix reuse |
| Existing manager tests | only the compatibility fixture path changed; other edits are additions |
| `KeyEnricher`, `EmbeddingIndex` (by reading) | same clamps, cooldown order, batch handling and embedded marking; the core is looked up at call time; `entries`, `restore`, `get`, `sync_embeddings` and `_chunks` still dispatch through the facade; a search of the repository's Python found no remaining user of the removed private names |
| `pyproject.toml`, workspace `Cargo.toml`, CI, READMEs | path updates and the new architecture check step |
| Old flat crate paths | remaining hits are valid same-layer paths or historical files |

## Checks run in this step

| Check | Result |
|---|---|
| `cargo test --workspace --exclude context-python --offline` | 205 passed, 0 failed, 2 ignored |
| `cargo clippy --workspace --all-targets -- -D warnings` | passed |
| `cargo fmt --all -- --check` | passed |
| `tools/check_architecture.py` | passed |
| `release_gate.py source` | passed |
| `tools/check_release.py` | passed (plugin 0.8.0, engine 0.4.0) |
| `tools/evidence.py --check` | up to date |
| `release_gate.py artifacts` | **not run** (no sdist; `maturin sdist` needs approval) |
| Engine and plugin pytest suites, Python probes | **not run** (wheel build and pytest need approval) |

After the R1 fix, `release_gate.py source`, `tools/check_release.py` and the Rust workspace tests (205 passed,
2 ignored) were run again and passed.

## Earlier splits against Git HEAD

Method: functions and type declarations were compared item by item, ignoring comments, whitespace and (for
declarations) visibility. Bare `pub` item names were compared separately. Python used AST equality per
function. Every changed item in `engine.rs`, `search.rs` and `engine.py` was then read against HEAD. The
scripts are `cmp_head.py`, `cmp_pub.py` and `diff_head.py` in `nutcracker-engine-src/target/tmp/` (ignored by
Git).

| Split or file | Result |
|---|---|
| `context-assembly` into `context-planner` and `authorized.rs` | same types, constants, algorithm, digest field order and public paths (by reading) |
| manager `model.rs`, auth, ledger, audit, memory `repository.rs` | all functions and type declarations identical; no `pub` item lost or gained |
| `context-domain`, `context-application`, memory `lib.rs`, other manager top-level files | identical |
| manager `engine.rs` into `engine/` | 55 of 66 functions identical; the other 11 keep their behaviour: validation order, store transactions, idempotency digests, error mapping, build phase order, points where clearing and prefix state change, ranking formulas and warning order. One new `pub fn locate` |
| manager `search.rs` into `search/` | 25 of 26 functions identical; `set_vectors` differs (R5) |
| `context-python/src/lib.rs` | only `locate` differs: its loop moved into the manager and still runs under one lock |
| `engine.py` into `_engine/`, plus `aio.py` | same delegation, argument order, late lookup of the core, and user-facing warning frames (counted by reading) |
| `__init__.py` | adds the `NutcrackerRuntime` and `CaptureResult` exports; other modules that exist at HEAD are unchanged |
| plugin `nc_store.py` and `nc_hook.py` into `outputs/` | formatting functions unchanged; capture decisions and `.cmds.json` handling match; every `store.*` name used by scripts and tests is still provided; differences in R6 |

`outputs/runtime.py`, `outputs/cli.py` and `outputs/mcp.py` have no single HEAD source and were not compared
(step 4 reviewed the output runtime).

### R5 - Intended fix: `set_vectors` rejects a mixed-dimension first batch

At HEAD, when no vectors were stored yet, one call with vectors of different lengths passed validation and
corrupted the flat vector array. `search/vectors.rs` now rejects it before changing anything, and a new test
covers this.

### R6 - Behaviour changes made with the `outputs/` move (not regressions)

- Windows file locking was added.
- `prune` holds each session's lock and no longer deletes `.lock` files, so those now accumulate.
- Restoring through MCP checks every part of a split output for quarantine, under the session lock.
- Storing an output removes a stale part mapping for a reused entry id.
- `SessionStart` skips pruning when the engine is unavailable.
- `NUTCRACKER_RESTORE_MAX_CHARS` is read on each call instead of at import.
- Setup runs in isolated mode, checks that `outputs` imports, and retries with `--force-reinstall`.

## Bundled wheel: not rebuilt in step 11 (rebuilt in step 13)

`nutcracker-claude-code/engine_patch/*.whl` is dated 02:08, older than the step 10 Python changes and the
step 6-9 Rust changes. The wheel in `target/wheels/` (21:45) is also older than steps 6-10. In this attempt
`maturin build` was denied. `build.sh` and other routes to the same build were not tried, to avoid bypassing
the denial. After approval, run:

```sh
/home/mor/.local/bin/maturin build --release --offline -m /home/mor/Desktop/Nutcracker/nutcracker-engine-src/crates/interfaces/context-python/Cargo.toml --out /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/wheels-step11
```

Then copy the wheel into `nutcracker-claude-code/engine_patch/`, compare its Python files with
`python/nutcracker_ai/`, and run the plugin tests.

## Commands that need `/allow`

- `/home/mor/.local/bin/maturin build` and `/home/mor/.local/bin/maturin sdist`
- `/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pip install --force-reinstall <wheel>`
- `/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest`, also wrapped in
  `/usr/bin/timeout`

## Independent verification

These results describe the artifacts at the time of step 11. Step 13 replaced the bundled wheel and ran
the restored artifact gate. See the [consolidated system review](SYSTEM_REVIEW.md#5-verification-record)
for the final results.

- Built a wheel from the current tree and installed it into a temporary package directory. Confirmed that
  both `KeyEnricher` and the compiled extension loaded from that install. The offline engine suite passed
  159 tests with five optional-integration skips, using the baseline's asyncio wakeup workaround. The
  six live provider tests were excluded. The plugin suite passed all 60 tests, and `nutcracker mcp --help`
  succeeded. This resolves the stale-install verification gap in R2 for the offline suites.
- Built sdists from the checksum-verified snapshot and the current tree. Both omit `context-assembly`.
  The snapshot gate rejected its sdist for that omission, and the current gate accepted the current
  wheel and sdist. A locked wheel build from the extracted current sdist also succeeded, so the missing
  crate does not prevent building the Python wheel. R1 is a change to the release requirement.
- The bundled plugin wheel still defines the old module-level `sync_keys` function. The plugin setup
  test passed with that wheel, so it verifies installability but does not establish source parity.
- The Rust suite reproduced 205 passes and two ignored tests. Architecture, source release, version,
  evidence and plugin archive integrity checks passed. The comparison of the earlier splits that was
  open at that point is now recorded above. The R1 observations in this section describe the gate before
  it was restored.
