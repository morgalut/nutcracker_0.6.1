# Step 19 P0 review

**File-backed audit fails to open on Windows and other non-Unix targets before creating files.** Runtime verification was on Linux x86-64 with CPython 3.14. The token caps and reserved audit path suffixes introduced in steps 2 and 6 are compatibility changes.

## Step 10 verification

- The 3,072-component self-match scored 0.9999755620956421 with the former scalar accumulation, outside the 0.00001 tolerance. The regression passed with the current f64 dot product in both debug and release. Scores still use the existing f32 rounding at the ranking boundary.
- Both subclass-constructor cases failed with the step 8b implementation and passed with the saved policy restored, with and without file-backed audit. The invalid saved-policy case passed both before and after the change. Bad options and invalid saved policies leave the audit directory untouched in the tested cases.
- Steps 8b and 10 were reversed and reapplied in an isolated copy using `git apply --check` before each apply. The reapplied files matched the working files byte for byte.

## P0 coverage

| Area | Review and regression evidence |
| --- | --- |
| Token arithmetic | `model/policy.rs` bounds message overhead and `engine/apply/entries.rs` checks per-entry costs for add, correction and compaction, including journal replay. The 100,000-slot cap bounds aggregate additions and `engine/build/report.rs` widens percentage arithmetic. All eight token regressions passed in debug and release. |
| Vector normalization and storage | `search/vectors.rs` validates the full replacement before removing rows, accumulates norms in f64 and compacts owner and value rows together. The release cases covered extreme and subnormal values, mixed magnitudes, invalid replacements, reindexing and 100 replacement cycles. The manager retrieval regression also checked quarantine and corrections. Allocated capacity is reusable and can retain its high-water mark. |
| Audit path collisions | `context-audit/src/store/mod.rs` canonicalizes the parent and uses per-file side paths plus a shared legacy lock. Regressions covered sibling files, reserved names, legacy writers in both directions, directory aliases, symlink rejection and non-UTF-8 file names. |
| Idempotency scope | `context-memory/src/repository/transaction/mod.rs` uses the same tenant/principal/key scope at reservation and commit and rechecks under the commit lock. Audit and repository contracts exercised replay, conflict and principal isolation. |
| Uncertain audit commits | The audit store marks the handle poisoned through the post-rename directory sync, and the repository publishes only after the audit succeeds. Fault-injection tests verified that clones reject retries, reopen reconciles, and the repository and manager retain their prior published state. Power-loss durability was not tested. |
| Reload and recovery | `engine/session.rs` validates and replays before opening the sink. Rust and Python cases covered malformed, legacy, and locked sessions, one load event per reload, subsequent writes, and closing while a view is alive. Python audited load replays the journal twice to supply the subclass constructor with the saved policy before attaching audit. This adds startup work and temporarily retains two replayed cores. |
| Concurrent build publication | PyO3 publishes the completed view while holding the engine lock. The Python concurrent Core regression compared publication to cache-prefix order. |

## Verification results

- Rust workspace debug suite: 259 passed, 0 failed, 2 ignored. Release: 8 token-limit and 10 vector tests passed. Clippy with warnings denied, rustfmt and the architecture check passed.
- A current release wheel was built with `maturin build --offline --release` and installed in a fresh CPython 3.14.4 virtual environment. An isolated `python -I` import confirmed that subprocesses also loaded the installed package.
- The full unmodified `python -m pytest -vv -p no:cacheprovider python/tests` run inside Codex collected 183 tests. It reached 21 passed, 0 reported failures and 6 skipped before the 10-second timeout (exit 124) in `test_async_why_missing`. Those are partial counts.
- The full suite completed in the same environment with a temporary asyncio wakeup diagnostic and zero polling. **171 passed, 0 failed, 12 skipped.** Six skips require live provider opt-in, one requires a non-Unix target and five require optional dependencies.

## Async stall diagnosis

The earlier isolated runs timed out in both `test_async_why_missing` and `test_async_load_forwards_audit_path`. In the current isolated runs under `PYTHONASYNCIODEBUG=1`, `test_async_why_missing` timed out again (exit 124), and the load test could pass despite the same wakeup error. In both tests asyncio logged `PermissionError: [Errno 1] Operation not permitted` from `csock.send(b'\0')` in `asyncio/selector_events.py`. The worker finishes, but the selector receives no wakeup. A standard-library-only control reproduced the same error and timeout without loading Nutcracker.

```sh
PYTHONASYNCIODEBUG=1 timeout 5s python -c '
import asyncio, logging
logging.basicConfig(level=logging.DEBUG)
print(asyncio.run(asyncio.to_thread(lambda: 123)))
'
```

For the diagnostic run, a script outside the repository replaced asyncio's socket `send` and `recv` calls with `os.write` and `os.read` on the same nonblocking socket-pair descriptors. The selector and its wakeup mechanism stayed event-driven. The control returned 123, and both named tests passed in the full suite. This isolates the observed hangs to the blocked wakeup in the test environment. The SDK and tests are unchanged.

**P0 gate remains unverified.** The available execution environment is sandboxed and cannot launch an outside-sandbox process. The required unmodified outside-sandbox run has no pass, fail or skip counts.

## Step 20: attempt from Claude's shell

The unmodified suite did not run, so there are still no pass, fail or skip counts. Claude's headless shell denied two commands with "This command requires approval":

1. Creating a fresh virtualenv: `/usr/bin/python3.14 -I -m venv --system-site-packages <engine>/target/step20/venv`.
2. A direct pytest run against the unpacked step 19 build: `timeout 300 /usr/bin/python3.14 -B -m pytest -vv -p no:cacheprovider ... -o pythonpath=target/step19/site <engine>/python/tests`.

Here `<engine>` stands for the absolute path of `nutcracker-engine-src`. No other variations were tried. These denials come from the permission mode and say nothing about the engine or the async stall.

Before the attempt, `diff -rq` found no differences between `python/nutcracker_ai` and `target/step19/site/nutcracker_ai` (excluding compiled files). A `find -newer` check found no files newer than the step 19 wheel under `crates/` or `python/` after excluding generated `.pyc` files. `Cargo.toml` and `Cargo.lock` were also older than the wheel. `target/venv` holds an older build, so don't use it for this check.

### To close the gate

Run these from `nutcracker-engine-src` in your own terminal, outside any sandbox, one at a time. They were not run here. They assume the system Python 3.14 provides `venv`, `pip` and `pytest`.

```sh
/usr/bin/python3.14 -m venv --system-site-packages target/step20/venv
target/step20/venv/bin/python -m pip install --no-index --no-deps target/step19/nutcracker_ai-0.4.0-cp310-abi3-manylinux_2_34_x86_64.whl
timeout 300 target/step20/venv/bin/python -B -m pytest -vv -p no:cacheprovider python/tests
```

Installing the wheel matters because some tests start `python -I` subprocesses, which ignore `PYTHONPATH` and pytest's `pythonpath` setting. If `target/` has been cleaned or the sources have changed, rebuild with `maturin build --offline --release` and install the new wheel.

The gate passes if the run exits with code 0 and reports no failures. The diagnostic run collected 183 tests, with 171 passed and 12 skipped. Those counts are only a reference, and skips can differ with the optional packages installed. Exit code 124 means the 300-second limit was reached.
