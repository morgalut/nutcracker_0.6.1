# Handoff: first refactoring slice (2026-11-27)

## Chosen slice and why

**Phase 0 of `DDD_OOP_PLAN.md`, limited to B1 and B2** (missing or old engine).

- Phase 0 is the first incomplete phase. Rule 3 forbids moving code without a passing baseline and pinning
  tests, so no domain types or module moves were started.
- The file name says "PHASE1" as requested. The content is plan **Phase 0**, which is not finished.
- The user's follow-up listed the next steps: snapshot, baseline, failing tests, fix, rebuild and wheel check,
  pinning tests, first refactoring change. That is why source and tests were edited here, although the
  task's owned-files list named only this file.

## Plan compared with the code

- B1 was real by code reading. `nc_mcp.py` was affected too: it imported `nc_store` and called
  `store.env_int` at import time. The plan names only the hooks.
- B1 had a second part: `session_start` called `store.prune` before checking for the engine, so delaying the
  import alone would have hidden the setup note.
- B2 confirmed. `setup.py` only checked `import nutcracker_ai`.
- The bundled wheel (`engine_patch/nutcracker_ai-0.4.0-…whl`) has **no `nutcracker_ai/outputs/`** (`unzip -l`).
  The package in `nutcracker-claude-code/.venv` is also 0.4.0 without `outputs/`.
- B3 confirmed by running `check_release.py`.
- Outdated: the plan says nothing was built or tested. The Rust baseline now exists (below).
- Outdated after this slice: the B1 and B2 locations, and the "plugin copy only" test listed under Phase 1.
- Still true: `outputs/` and `test_output_runtime.py` are untracked. The new `test_degraded_engine.py`,
  the plan and this file are new too, so `git commit -a` would leave them out.
- Not rechecked: the "Bugs to fix separately" list and the line numbers used by Phases 2-4.

## What changed

Paths are under `nutcracker-claude-code/`.

| File | Change |
|---|---|
| `scripts/nc_store.py` | The engine loads on first use through a cached `load()`, not at import. `capture` and store names are still reachable as attributes. The source-checkout fallback is unchanged. |
| `scripts/nc_hook.py` | Calls `store.capture`. The full `engine_available()` also requires `store.load()`. `session_start` prunes only when the engine is usable. The setup note now says "(or is too old)". |
| `scripts/nc_mcp.py` | No engine access at import. `MAX_CHARS` became `DEFAULT_MAX_CHARS`; the env setting is read in `cap()`. |
| `scripts/setup.py` | Checks that the installed engine imports `outputs.processing` and `outputs.store`, with `-I`. New failure message. |
| `extras/variant_with_agent/scripts/{nc_store,nc_hook,nc_mcp,setup}.py` | Same changes. |
| `tests/test_degraded_engine.py` (new) | Runs a copy of `scripts/` alone against a missing and an old stub engine: SessionStart note, Pre/PostToolUse silent, `--emit` with and without `NUTCRACKER_DISABLE`, MCP start and tool error. |

The `pre_tool_use` quick check is unchanged. With an old engine and no source checkout,
`store.safe_session_id` raises, `main()` catches it, and the command is not wrapped.

## Verification

| Command | Result |
|---|---|
| `cargo fmt --all -- --check` | Passed |
| `cargo clippy --workspace --all-targets --offline -- -D warnings` | Passed |
| `cargo test --workspace --exclude context-python --no-fail-fast --offline` | Passed: 200 passed, 0 failed, 2 ignored |
| `python3 tools/check_release.py` | **Fails, both before and after the edits (B3):** extras version 0.7.0 != 0.8.0; no `## 0.8.0` changelog section. No extras script drift reported (it compares `nc_hook`, `nc_store`, `nc_mcp`, not `setup.py`). |
| `nc_mcp.py` `tools/list`; `nc_hook.py` with an unknown event (repo venv) | Both ran; the list was correct and the hook was silent |
| Any pytest suite | **Not run.** The repo venv has no pytest, and using `/usr/bin/python3 -m pytest` needed approval. |

- Rust sources were not edited.
- There is no Python baseline. The new tests were never seen to fail before the fix or pass after it, so
  **treat the B1/B2 fix as unverified**.
- **No snapshot was made.** The temporary-index `git add -A` needed approval. Edits went ahead without it;
  they are the ones in the table above. `check_release.py` showed no extras drift before the copy over the
  three extras scripts, and both `setup.py` copies were read first.
- `build.sh` was not run and the wheel was not rebuilt. `~/.nutcracker-venv` is outside the session's allowed
  folders (`/add-dir /home/mor/.nutcracker-venv` grants access), and the build also installs from the network.
- Not checked: which plugin copy and Python the live Claude Code session uses.

**Expected consequence:** `test_plugin.py::test_setup_installs_engine_into_its_own_venv` should now fail (or
skip if dependencies are unavailable) with the current bundled wheel, because that wheel really is too old.
Rebuild the wheel; do not weaken the check. Do not release the plugin before then.

## Remaining steps for Codex

1. Save a snapshot that includes the untracked files.
2. Get pytest working. Run `python -m pytest -q tests/test_degraded_engine.py` against the pre-fix scripts
   (taken from the working tree before this slice, not from `HEAD`, whose `nc_store.py` was self-contained)
   to confirm it reproduces the crash, then against the current ones. If step 1 came too late to provide the
   old versions, restore the top-level `try/except` import in a temporary copy.
3. Run the full engine and plugin suites and record the results.
4. Decide the engine version (question 1). Without a new one, `pip --upgrade` is expected to keep an installed
   0.4.0 even if the rebuilt wheel has new code (untested).
5. Rebuild with `./build.sh`. Check the new wheel contains `nutcracker_ai/outputs/`, then test setup both on a
   fresh `NUTCRACKER_HOME` and as an upgrade over the old 0.4.0.
6. Resolve B3 (question 2).
7. Commit the fixes separately from any refactor (rule 2), including the untracked files.
8. Plan Phase 1: add the pinning tests.
9. Plan Phase 2, first move only: pure helpers out of `engine.rs`.

## Files Codex owns

All paths from the repo root.

- Plugin: `nutcracker-claude-code/scripts/{nc_store,nc_hook,nc_mcp,setup}.py`, their copies in
  `nutcracker-claude-code/extras/variant_with_agent/scripts/`, and
  `nutcracker-claude-code/tests/{test_degraded_engine,test_plugin}.py`.
- Version and wheel (after questions 1 and 2): `nutcracker-engine-src/pyproject.toml`,
  `nutcracker-engine-src/crates/context-python/Cargo.toml`, `nutcracker-engine-src/Cargo.lock`,
  `nutcracker-claude-code/engine_patch/`, `nutcracker-claude-code/CHANGELOG.md`,
  `nutcracker-claude-code/extras/variant_with_agent/.claude-plugin/plugin.json`.
- Phase 1 tests: `nutcracker-engine-src/crates/*/tests/`, `nutcracker-engine-src/python/tests/`,
  `nutcracker-claude-code/tests/`.
- First move: `nutcracker-engine-src/crates/context-manager/src/engine.rs` and the new `engine/` modules.
- Already uncommitted before this slice, to be preserved:
  `nutcracker-engine-src/python/nutcracker_ai/outputs/`, `python/tests/test_output_runtime.py`, and the other
  modified files in `git status`.

## Behaviour to preserve

- Hooks exit 0 and leave the original output untouched on any failure. `--emit` prints the original output,
  including with `NUTCRACKER_DISABLE=1`.
- Output is replaced only after the full text is saved.
- SessionStart's setup note goes to `systemMessage` only, never into model context.
- Both MCP servers stay separate. Tool names, schemas, refs and storage paths stay the same.
- `nc_store` keeps exposing the engine store's names (`ab/agentloop.py` uses `nc_store.gist`; tests use
  `split_parts`).
- The `outputs` source-checkout fallback keeps working.
- The `nc_hook`, `nc_store` and `nc_mcp` copies in `extras/` stay byte-identical.
- Plan rule 4: public APIs, error strings, serialized field order, digests and storage paths. The two changed
  user messages above belong to the B1/B2 fix.

## Test commands

```sh
cd nutcracker-engine-src
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --exclude context-python --no-fail-fast
cd .. && python3 tools/check_release.py
./build.sh --no-zip     # needs ~/.nutcracker-venv and network; may replace the bundled wheel
```

Results are under Verification.

## Open questions (need a user decision)

1. Which engine version should the rebuild use (for example 0.5.0, as a new feature)? `VERSIONING.md` requires
   `tools/bump_version.py`, which the plan says misses the `context-python` Cargo version.
2. B3: what should the 0.8.0 changelog section say, and should the extras variant move to 0.8.0?
3. Phase 3: may `AuthorizedCandidate` / `plan_authorized` move? It changes an import path.
4. Removing `context-auth` / `context-ledger` is a scope decision outside this refactor. Nothing was removed.
