# Consolidated system review

Date: 2026-11-27. Architecture: [ARCHITECTURE.md](../ARCHITECTURE.md).

This merges four reports. Each holds the code traces, line numbers and full suggested fixes behind the IDs below.

| Prefix | Report | Scope |
|---|---|---|
| ENG | [engine-rust.md](engine-rust.md) | Rust engine |
| PY | [python-plugin.md](python-plugin.md) | Python API, output runtime, plugin |
| PROC | [processes.md](processes.md) (its own IDs: R1, P1, I1 and so on) | build, CI, release, evaluation |
| REG | [restructure-regressions.md](restructure-regressions.md) | restructure regressions |

The ENG and PY reports have no IDs, so findings are cited by report and name. ENG and PROC use paths from before
the crate move in places: `crates/<crate>` is now `crates/<layer>/<crate>`.

## 1. Summary

- **Restructure:** no behaviour regression was found in the comparisons with the pre-restructure snapshot and
  with Git HEAD. Parts were checked only by reading, and some files were not compared (section 2).
- **Step status:** the independent regression review (step 11) is marked **failed** after two tries and was not
  retried as a tracked step. Its report also records later independent checks that closed the offline test gap.
  Step 13 results are in sections 5 and 7.
- **Release remains blocked:** the rebuilt plugin wheel matches the source. The engine artifact gate rejects the sdist because it omits `context-assembly` (O2).
- **Defects:** confirmed bugs outside the restructure are **unfixed**. Section 4 ranks them. The highest risks are
  in release and packaging, audit durability and untrusted-content wrapping.
- **Versions:** plugin 0.8.0, engine 0.4.0. The engine version stays until decision D1.

## 2. Restructure result

Done: crates grouped into layer folders; a dependency check added to CI; the manager model and the auth, ledger,
audit and memory-repository files split by concept; `ToolPairRegistry` and `BuildMemory` added; Python enrichment
moved into `KeyEnricher` and `EmbeddingIndex`. Characterization tests and fixtures were added before the moves.

Limits of the comparison (REG):

- `outputs/runtime.py`, `outputs/cli.py` and `outputs/mcp.py` have no single HEAD source and were not compared.
  The step 4 review covered the output runtime.
- `context-assembly` against HEAD, and `KeyEnricher` and `EmbeddingIndex`, were checked by reading.
- There is no byte-for-byte differential run against a separately built pre-restructure engine (ENG).

Non-blocking differences: one internal warning now resolves to a different library frame (R3); one section comment
and one doc link line changed (R4).

Earlier changes found against HEAD that are not regressions: `set_vectors` now rejects a first batch with mixed
vector lengths (R5, a fix); the move to `outputs/` made deliberate plugin changes such as Windows locking, session
locks during prune (so `.lock` files now remain) and part-by-part quarantine checks on MCP restore (R6).

For the new git commit: the old flat crate files show as deleted. The new layer folders, new modules and
`tools/package_plugin.sh` (untracked at the time of the process review) must be committed with those deletions.

## 3. Open items from the restructure

| ID | Item | State |
|---|---|---|
| O1 | Bundled wheel was stale. | Resolved in step 13. Rebuilt and replaced the Linux x86_64 wheel at version 0.4.0. All 42 Python and typing files match the tree byte for byte. |
| O2 | **`release_gate.py artifacts` and `context-assembly`.** Details below. | Open, for the user. Leave the gate unchanged. |
| O3 | A plain venv `pytest` run can import an old installed package, and the edited warning tests also pass against old code (REG R2). | Verified in step 13 using an isolated venv and explicit import paths (section 7). |
| O4 | Stale comment `See search.rs` in `context-manager/src/engine/mod.rs`. | Corrected in step 13 to refer to the `search` module. |

### O2: the artifact gate

- The gate requires `crates/application/context-assembly/Cargo.toml` in the sdist. A restructure step had removed
  this requirement. It has been restored under the new path.
- Sdists built from both the pre-restructure snapshot and the current tree omit the crate. `context-python` does
  not depend on it. The gap therefore **predates the restructure** and is not a restructure blocker.
- The restored artifact gate exited 1 in step 13. The sole reported failure was the missing
  `crates/application/context-assembly/Cargo.toml` in `nutcracker_ai-0.4.0.tar.gz`.
- An offline, locked wheel build from that extracted sdist succeeded using a clean Cargo target directory.
  The gate's claim that this omission prevents the wheel build is incorrect.
- `engine-release.yml` runs this gate before publishing, so the omission blocks engine publication.
- The user decides whether the requirement should change or the sdist should include the crate. This links to D2.

## 4. Confirmed defects outside the restructure (unfixed)

Ranked by severity, then by exposure. Within the High group, the order is the suggested order of work.
"Evidence" says how the finding was established: **trace** means the engine or Python review confirmed it by
control flow, without necessarily reproducing it; **read** and **run** are the process report's labels.

### High

| # | Defect | Source | Evidence |
|---|---|---|---|
| H1 | Plugin packaging zips the folder as it is. `ab_runs/` (possible private session streams) and `.env` would ship. | PROC R1, P3 | read; fixture run |
| H2 | A plugin release tests a freshly built engine but ships the committed wheel, so a stale wheel can pass. Step 13 refreshed the current bundle. Future releases can still ship a stale wheel. | PROC P2, C3 | read |
| H3 | A plugin release does not require CI success or a commit on `main`, and skips several CI checks. | PROC P1 | read |
| H4 | Engine builds that differ share version 0.4.0. `pip --upgrade` keeps an installed 0.4.0, and setup forces reinstall only when two imports fail, so fixes may not reach users. | PROC S2, I1; PY stale-engine upgrade | read; PY simulated |
| H5 | The bundled wheel fits only Linux x86_64 with glibc 2.34 or later; other users depend on the package index. | PROC I2 | read |
| H6 | Audit deduplication can skip a distinct repository commit when two principals in a tenant reuse a key, leaving a commit without its own audit event. The normal manager constructor does not expose this case. | ENG | trace |
| H7 | A failure after the audit file is renamed can leave disk and memory different; a later write can overwrite the newer snapshot. | ENG | trace |
| H8 | Audit `.lock` and `.tmp` paths can collide with data paths, and a pre-existing sibling can be deleted. | ENG | trace |
| H9 | The version bump does not update the `context-python` Cargo version or lock file; the tag check misses it and the release fails late. | PROC V1, E1, S1 | run |
| H10 | The release gate's "default SDK dependencies" checks match optional extras too, while the package has no required dependencies and the README says both SDKs are installed. | PROC E2 | read; source gate run |
| H11 | The proof PDF tool would label 0.7.0 data with the current plugin version. | PROC A1 | read |
| H12 | The 0.8.0 benchmark is inconclusive (3 valid pairs; 34 of 40 runs invalid) and has no pre-registration. It must not be quoted as a saving. This is an evidence defect, not a code bug. | PROC A3 | read |

**High risk, not verified. Check these first, because the first could mean running someone else's code:**

- Setup asks the public index for `nutcracker-ai` with no version or hash pin. This is severe if the project does
  not own the name (PROC I3).
- The marketplace entry points at a repository folder, so release tags may not control what users receive
  (PROC I4).
- Opening a directory to sync it may break audited writes on Windows (ENG).

### Medium: trust, privacy and isolation

| # | Defect | Source |
|---|---|---|
| M1 | With outcome hints on, a cleared untrusted outcome can be emitted outside its wrapper. | ENG |
| M2 | A cleared untrusted tool call is never wrapped, so argument text can appear unwrapped. | ENG |
| M3 | Explicit trust overrides inherited distrust, so a caller can pin a trusted derivative of untrusted content. This is a trusted-caller boundary that needs documenting or enforcing. | ENG |
| M4 | Plugin session ids can normalise to one name; refs use short prefixes; MCP can reach any session in the same home, and search without a ref picks the latest across projects. | PY |
| M5 | Some sensitive artifacts (command index, Bash spool, command sidecar) use the process umask and predictable names. | PY |

### Medium: correctness and data

**Unverified (PY):** Windows file protection, lock contention and plugin launch behavior. The storage code has
a Windows locking branch and the plugin manifests invoke a shell launcher. Linux tests cover neither behavior
on Windows.

| # | Defect | Source |
|---|---|---|
| M7 | The Bash wrapper can hide and lose all output when the command uses `exec` or its own EXIT trap. Traced, not run. | PY |
| M8 | Multipart capture writes several files separately; a failure can leave them inconsistent, and a restore can silently return only the first chunk. | PY |
| M9 | Search can return only a continuation ref, which restores part of an output. Reproduced. | PY |
| M10 | Restore on fresh storage raises `FileNotFoundError`. Reproduced; the code path is still in `outputs/runtime.py`. | PY |
| M11 | Retention leaves lock files, abandoned spools, sidecars and temporary files. | PY |
| M12 | A JSON-action retry can add the successful prefix again. | PY |
| M13 | Concurrent async checked builds share and mutate one policy and tokenizer state. | PY |
| M14 | Required-entry degradation ignores `exclude_tools` and `clear_inputs`. | ENG |
| M15 | A focused build can drop a summary and still leave its originals excluded. | ENG |
| M16 | Pinning a covered entry succeeds but does not make it required. | ENG |
| M17 | The recent-token cap counts a tool pair twice. | ENG |
| M18 | Correcting an already cleared entry leaves a stale placeholder cost. | ENG |
| M19 | A policy change can leave excluded or disabled content cleared. | ENG |
| M20 | Large caller-supplied token counts can overflow build arithmetic. | ENG |
| M21 | A bare audit filename reports failure after publishing the file. | ENG |
| M22 | Gemini token counting omits the system instruction, so the budget check can be too low. | PY |
| M23 | Async Google silently ignores `tools=`. | PY |
| M24 | Setup and the launcher can use different interpreters, so setup can report success for the wrong one. | PY |
| M25 | The fail-open and byte-preservation guarantee has exceptions (launch, timeout, redirection, text decoding). The reviewed claim was refuted. | PY |

### Medium: process and evidence gaps

| # | Gap | Source |
|---|---|---|
| M26 | `build.sh` needs Linux x86_64 to finish, can change the tracked wheel or leave two, and skips fmt, clippy, the source gate and adversarial evaluation. It also does not run `check_architecture.py`. | PROC B1-B4 |
| M27 | CI has no Windows job, no Python 3.11 or 3.12 engine run, no packaging or manifest check, and no source-parity check for the committed wheel. | PROC C1-C4 |
| M28 | Release hardening: a version test that cannot fail, stale adversarial results accepted, platform metadata and matrix mismatches, a moving publish action, and an extras install that may resolve the engine from the index. | PROC E3-E6, E9 |
| M29 | Extras drift in `setup.py`, `run.sh`, hooks and commands goes unchecked. | PROC S3 |
| M30 | Upgrade instructions are incomplete and the repository URL differs between guides. | PROC I5, I6 |
| M31 | A/B pipeline: summaries are not recomputed, invalid runs are counted, provenance is incomplete, the preflight can accept an inactive plugin, resume and merge do not check configuration, run status is not marked, hand-typed PDF facts, and no regression thresholds. | PROC A2, A4-A9, A11 |
| M32 | The A/B harness can strand a budget reservation and temporary folders after an unexpected error. | PY evaluation harness |
| M33 | Stale or wrong documentation, including the release tag and Python matrix in `CONTRIBUTING.md`, the local install guide, and a shipped patch that targets the removed `engine.rs`. | PROC "Stale documentation" |

### Low

- Replacing vectors or reindexing grows buffers through tombstones (ENG).
- Manager state and repository revision rules have split ownership; a design point (ENG).
- The investigator variant duplicates entry points, and the source fallback can hide packaging defects (PY).
- Output adapters implement separate retrieval policy; plugin search lacks the runtime's explicit quarantine
  filter (PY).
- Packaging staging folder, build tool pinning and checks, untested minimum Rust version, loose changelog checks,
  missing deck check, manual publish condition, narrow sdist file list, non-atomic bump, no engine changelog, a
  setup test that checks imports only, and unchecked README numbers (PROC R1 low part, B5, B6, C5, P4, P5, E7, E8,
  S4, S5, I7, A10).
- The plugin MCP `initialize` response reports server version 0.6.0 while the plugin is 0.8.0. Step 12 verification
  confirmed this over stdio.

Overtaken since the earlier reports:

- PY "Enrichment bypasses facade ownership" (Medium) was addressed by the `KeyEnricher` and `EmbeddingIndex`
  split.
- The wheel reviewed in PY matched the source when reviewed, went stale during the restructure, and was refreshed in step 13 (O1).

Refuted and needing no fix: corruption from a mixed-dimension first vector batch in the current tree (fixed,
tested), a build-order or failed-build state change from the engine split, and a ranking change from the search
split (all ENG).

## 5. Verification record

Step 13 ran the final checks on Linux x86_64 with CPython 3.11.16.

| Check | Result |
|---|---|
| Locked offline Rust workspace tests excluding `context-python` | 205 passed, 2 ignored |
| Rust formatting and locked offline Clippy on all workspace targets | Passed |
| Architecture, source release, version and evidence checks | Passed |
| Engine pytest with the rebuilt wheel | 159 passed, 5 optional-integration skips. The direct run stalled after 21 passes. The complete run used the [baseline asyncio wakeup workaround](../refactoring/BASELINE.md). |
| Plugin pytest with the rebuilt wheel | 60 passed, including the offline bundled-wheel setup test |
| `nutcracker mcp --help` | Passed |
| Bundled wheel | Replaced. Archive integrity passed and all 42 Python and typing files matched. |
| Restored artifact gate with the final sdist and wheel | Failed with the single, known `context-assembly` omission (O2). |
| Locked offline wheel build from the extracted final sdist | Passed with a clean Cargo target directory. |

The six live provider tests were excluded. Windows behaviour, live Claude Code behaviour, GitHub workflow runs,
PyPI and repository settings, a full `build.sh` run, PDF generation and live A/B runs remain unverified.

## 6. Decisions for the user

D1-D10 come from the process report, which explains each one.

| # | Decision |
|---|---|
| D1 | Next engine version, and release order relative to the plugin. The version stays 0.4.0 until then. |
| D2 | Keep or remove `context-auth`, `context-assembly` and `context-ledger`. |
| D3 | PyPI publication and name ownership; whether setup may query the index until then. |
| D4 | Canonical repository name and URL. |
| D5 | Supported operating systems, architectures, Python versions and minimum Rust version. |
| D6 | Anthropic and Google SDKs required or optional. |
| D7 | Whether the binary wheel stays in git, and how users are pinned to releases. |
| D8 | Evidence required for a plugin release; status of the 0.8.0 benchmark and deck. |
| D9 | Plugin archive contents, the extras variant and the licence file. |
| D10 | Whether local paths in committed results may be redacted. |
| O2 | Artifact gate: change the `context-assembly` requirement, or include the crate in the sdist. |

## 7. Final wheel and import verification

The final wheel was force-reinstalled offline into a fresh virtual environment. The paths below are relative
to the repository root and were verified before the test suites. The imported enrichment module defines
`KeyEnricher`.

- `nutcracker-engine-src/target/step13/venv/lib/python3.11/site-packages/nutcracker_ai/__init__.py`
- `nutcracker-engine-src/target/step13/venv/lib/python3.11/site-packages/nutcracker_ai/_core.abi3.so`
- `nutcracker-engine-src/target/step13/venv/lib/python3.11/site-packages/nutcracker_ai/_engine/enrichment.py`

The bundled wheel's SHA-256 is `3441fdb85a7c14fdd4946268e380edd65048cecdc6f785f51877c03566958589`.

## 8. Suggested order of later work

1. Check ownership of the PyPI name (D3).
2. Restrict the plugin archive (H1) and tie releases to the tested wheel and commit (H2, H3).
3. Fix version bumping and the gates (H9, H10), decide D1, then address upgrades (H4).
4. Fix audit durability (H6-H8, M21).
5. Fix wrapping and isolation (M1-M5), then output data loss (M7-M10).
6. Fix the remaining engine and Python correctness defects.
7. Fix PDF labels before making another PDF (H11), then close CI, evidence and documentation gaps.
