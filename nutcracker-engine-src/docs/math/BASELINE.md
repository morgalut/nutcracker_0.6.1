# Nutcracker Rust baseline

## Rules

- The working tree has a large UNCOMMITTED refactor: crates moved to crates/<layer>/<crate>, and old paths show as deleted. Never run git reset, checkout, restore, stash, clean or commit.
- Do not run build.sh.
- Do not touch nutcracker-claude-code/ (including engine_patch/), version numbers or .github/.
- Do not write into nutcracker-engine-src/dist/, because release_gate fails if it is non-empty.
- Use one simple command per Bash call, with absolute paths.

## (a) Rust tests

```bash
cargo test --manifest-path /home/mor/Desktop/Nutcracker/nutcracker-engine-src/Cargo.toml --workspace --exclude context-python --no-fail-fast
```

**PASS** (exit 0). Across 31 test summaries, 205 passed, 0 failed, and 2 were ignored, matching the earlier report. The ignored tests were `bench_phases` and `bench_repo_create`.

## (b) Clippy

```bash
cargo clippy --manifest-path /home/mor/Desktop/Nutcracker/nutcracker-engine-src/Cargo.toml --workspace --all-targets -- -D warnings
```

**PASS** (exit 0), with no warnings or errors.

## (c) Formatting

```bash
cargo fmt --manifest-path /home/mor/Desktop/Nutcracker/nutcracker-engine-src/Cargo.toml --all -- --check
```

**PASS** (exit 0), with no formatting differences reported.

## (d) Architecture

```bash
python3 /home/mor/Desktop/Nutcracker/nutcracker-engine-src/tools/check_architecture.py
```

**PASS** (exit 0). Output was `Rust workspace dependency rules passed.`

## (e) Python runtime and wheel

```bash
python3 -m venv /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv
```

**PASS** (exit 0). The command reused the target environment, which already had importable pytest.

```bash
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pip install maturin pytest
```

**NOT VERIFIED** (exit 1). The package index could not be resolved. Output included `[Errno -2] Name or service not known` and `ERROR: No matching distribution found for maturin`.

```bash
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pip install /home/mor/Desktop/Nutcracker/nutcracker-engine-src
```

**NOT VERIFIED** (exit 1). Build dependency installation stopped before the wheel was built. Output included `[Errno -2] Name or service not known` and `ERROR: No matching distribution found for maturin<2.0,>=1.7`.

```bash
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest -q /home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests
```

**NOT VERIFIED**.

**Stale install warning:** neither pytest result below describes the current source. The existing virtual environment already held a `nutcracker_ai` 0.4.0 install in `site-packages`, from an earlier wheel in `target/wheels/` (per its `direct_url.json`). Its `_core.abi3.so` is dated 2026-11-27 21:45 and is older than many `.rs` files under `crates/` by modification time. Its `engine.py` and `_engine/enrichment.py` also differ from `python/nutcracker_ai/`. Do not use the partial pass count or the stall as a regression baseline. Rerun (e) after a fresh install of the current source succeeds. The cause of the stall has not been diagnosed.

The run in the existing virtual environment stopped making progress and was interrupted (exit 130). Its partial output was `ssssss.....................` (21 passed, 0 failures reported, and 6 skipped before interruption). No final test summary was produced, and the fresh wheel install had already failed.

The next test in collection order, `test_async_why_missing`, also stalled in isolation:

```bash
timeout 12s /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest -q -o faulthandler_timeout=5 /home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests/test_audit_fixes.py::test_async_why_missing
```

The diagnostic exited 124 and printed `Timeout (0:00:05)!`. The main thread was in `selectors.select` via `asyncio.run` at `test_audit_fixes.py:114`. This records the stall in the existing environment.

## Initial working tree

Captured before writing this baseline with `git -C /home/mor/Desktop/Nutcracker status --short`.

```text
 M .claude-plugin/marketplace.json
 M .github/workflows/ci.yml
 M .github/workflows/engine-release.yml
 M .github/workflows/plugin-release.yml
 M README.md
 M build.sh
 M docs/evidence/EVIDENCE.md
 M nutcracker-claude-code/.claude-plugin/plugin.json
 M nutcracker-claude-code/CHANGELOG.md
 M nutcracker-claude-code/README.md
 M nutcracker-claude-code/engine_patch/nutcracker_ai-0.4.0-cp310-abi3-manylinux_2_34_x86_64.whl
 M nutcracker-claude-code/extras/variant_with_agent/.claude-plugin/plugin.json
 M nutcracker-claude-code/extras/variant_with_agent/CHANGELOG.md
 M nutcracker-claude-code/extras/variant_with_agent/README.md
 M nutcracker-claude-code/extras/variant_with_agent/scripts/nc_hook.py
 M nutcracker-claude-code/extras/variant_with_agent/scripts/nc_mcp.py
 M nutcracker-claude-code/extras/variant_with_agent/scripts/nc_store.py
 M nutcracker-claude-code/extras/variant_with_agent/scripts/setup.py
 M nutcracker-claude-code/scripts/nc_hook.py
 M nutcracker-claude-code/scripts/nc_mcp.py
 M nutcracker-claude-code/scripts/nc_store.py
 M nutcracker-claude-code/scripts/setup.py
 M nutcracker-claude-code/tests/test_plugin.py
 M nutcracker-engine-src/CONTRIBUTING.md
 M nutcracker-engine-src/Cargo.lock
 M nutcracker-engine-src/Cargo.toml
 M nutcracker-engine-src/README.md
 D nutcracker-engine-src/crates/context-application/Cargo.toml
 D nutcracker-engine-src/crates/context-application/src/clock.rs
 D nutcracker-engine-src/crates/context-application/src/lib.rs
 D nutcracker-engine-src/crates/context-application/src/ports.rs
 D nutcracker-engine-src/crates/context-assembly/Cargo.toml
 D nutcracker-engine-src/crates/context-assembly/src/lib.rs
 D nutcracker-engine-src/crates/context-assembly/tests/assembly_contract.rs
 D nutcracker-engine-src/crates/context-audit/Cargo.toml
 D nutcracker-engine-src/crates/context-audit/src/lib.rs
 D nutcracker-engine-src/crates/context-audit/tests/audit_contract.rs
 D nutcracker-engine-src/crates/context-auth/Cargo.toml
 D nutcracker-engine-src/crates/context-auth/src/lib.rs
 D nutcracker-engine-src/crates/context-auth/tests/handoff_contract.rs
 D nutcracker-engine-src/crates/context-domain/Cargo.toml
 D nutcracker-engine-src/crates/context-domain/src/digest.rs
 D nutcracker-engine-src/crates/context-domain/src/errors.rs
 D nutcracker-engine-src/crates/context-domain/src/events.rs
 D nutcracker-engine-src/crates/context-domain/src/head.rs
 D nutcracker-engine-src/crates/context-domain/src/ids.rs
 D nutcracker-engine-src/crates/context-domain/src/item.rs
 D nutcracker-engine-src/crates/context-domain/src/lib.rs
 D nutcracker-engine-src/crates/context-domain/src/scope.rs
 D nutcracker-engine-src/crates/context-domain/src/version.rs
 D nutcracker-engine-src/crates/context-domain/tests/digest_contract.rs
 D nutcracker-engine-src/crates/context-domain/tests/errors_contract.rs
 D nutcracker-engine-src/crates/context-domain/tests/ids_contract.rs
 D nutcracker-engine-src/crates/context-domain/tests/scope_contract.rs
 D nutcracker-engine-src/crates/context-ledger/Cargo.toml
 D nutcracker-engine-src/crates/context-ledger/src/lib.rs
 D nutcracker-engine-src/crates/context-ledger/tests/ledger_contract.rs
 D nutcracker-engine-src/crates/context-manager/Cargo.toml
 D nutcracker-engine-src/crates/context-manager/src/engine.rs
 D nutcracker-engine-src/crates/context-manager/src/error.rs
 D nutcracker-engine-src/crates/context-manager/src/lib.rs
 D nutcracker-engine-src/crates/context-manager/src/model.rs
 D nutcracker-engine-src/crates/context-manager/src/redundancy.rs
 D nutcracker-engine-src/crates/context-manager/src/search.rs
 D nutcracker-engine-src/crates/context-manager/src/tail_metrics.rs
 D nutcracker-engine-src/crates/context-manager/src/tokenizer.rs
 D nutcracker-engine-src/crates/context-manager/src/tokens.rs
 D nutcracker-engine-src/crates/context-manager/src/view.rs
 D nutcracker-engine-src/crates/context-manager/tests/fidelity.rs
 D nutcracker-engine-src/crates/context-manager/tests/manager.rs
 D nutcracker-engine-src/crates/context-manager/tests/memory.rs
 D nutcracker-engine-src/crates/context-memory/Cargo.toml
 D nutcracker-engine-src/crates/context-memory/src/lib.rs
 D nutcracker-engine-src/crates/context-memory/src/repository.rs
 D nutcracker-engine-src/crates/context-memory/tests/bench_repo.rs
 D nutcracker-engine-src/crates/context-memory/tests/transaction_contract.rs
 D nutcracker-engine-src/crates/context-python/Cargo.toml
 D nutcracker-engine-src/crates/context-python/src/lib.rs
 M nutcracker-engine-src/docs/contracts/canonicalization.md
 M nutcracker-engine-src/pyproject.toml
 M nutcracker-engine-src/python/nutcracker_ai/__init__.py
 M nutcracker-engine-src/python/nutcracker_ai/aio.py
 M nutcracker-engine-src/python/nutcracker_ai/engine.py
 M nutcracker-engine-src/python/tests/test_memory.py
 M nutcracker-engine-src/python/tests/test_search_and_bench.py
 M nutcracker-engine-src/tools/release_gate.py
?? docs/ARCHITECTURE.md
?? docs/GITHUB_PULL_REQUEST_GUIDE.md
?? docs/refactoring/
?? docs/review/
?? nutcracker-claude-code/tests/test_degraded_engine.py
?? nutcracker-engine-src/crates/application/
?? nutcracker-engine-src/crates/domain/
?? nutcracker-engine-src/crates/infrastructure/
?? nutcracker-engine-src/crates/interfaces/
?? nutcracker-engine-src/python/nutcracker_ai/_engine/
?? nutcracker-engine-src/python/nutcracker_ai/outputs/
?? nutcracker-engine-src/python/tests/test_output_runtime.py
?? nutcracker-engine-src/tools/check_architecture.py
?? tools/package_plugin.sh
?? what_change.md
```

## Current pre-change baseline

HEAD was `4521b1841f73ac27c1c3c950f1b6c012813966d3` with 39 modified, 51 deleted and 181 untracked paths, including the layered crate move. The initial index had no staged changes. Exact status, binary tracked diff, and SHA-256 of each untracked file were captured in `/tmp/nc-baseline.wxmtVD/{tree,tracked.diff,untracked.sha}`. The status snapshot SHA-256 was `9dfcdb8c477f8fde61240cd555c225b0f88a17019fb57ee7167617f5444bab27`. No branch, commit, reset or stash was needed.

Ubuntu 26.04.1 LTS, Linux 7.0.0-44-generic, x86-64, AMD Ryzen 7 7800X3D (8 cores, 16 threads, AVX and AVX2), 29 GiB RAM. Rust/Cargo 1.99.1 stable, rustc commit `58cf8f9c35b355199727627d07ae34a4e2846d67`, LLVM 23.1.1, default host target and Cargo profiles, with no RUSTFLAGS or target override. Maturin 1.16.0, Python 3.11.16 and system CPython 3.14, pytest 9.0.2. Full dependency graph from `cargo metadata --locked --offline --format-version=1` is in `deps.json` in the same temporary directory. The lockfiles pin dependency versions, including PyO3 0.30.1, tiktoken-rs 0.12.1, Rayon 1.12.0 and serde 1.0.229.

Commands ran from the engine root with `CARGO_NET_OFFLINE=true` for Rust builds. Peak RSS for Cargo commands includes build subprocesses.

| Exact command | Outcome | Peak RSS |
| --- | --- | ---: |
| `cargo check --workspace --all-targets` | Pass | 294216 KiB |
| `cargo clippy --workspace --all-targets -- -D warnings` | Pass | 159300 KiB |
| `cargo fmt --all -- --check` | Pass | |
| `python3 tools/check_architecture.py` | Pass | |
| `cargo test --workspace --release --no-fail-fast` | 264 passed, 2 ignored | 397508 KiB |
| `cargo check --workspace --no-default-features` | Pass | 31428 KiB |
| `cargo test -p context-manager --no-default-features` | 106 passed, 2 failed, 1 ignored. Tests 044 and 046 request the disabled built-in tokenizer. | 341956 KiB |
| `cargo test --release -p context-manager -- --ignored` | 1 passed | 511708 KiB |
| `cargo test --release -p context-memory -- --ignored` | 1 passed | 159840 KiB |
| `cargo run --release -p context-planner --example optimal_gap` | Pass. Mean gaps 8.55%, 0.54%, 3.28%, 1.02%. Worst 41.49%. | 28376 KiB |
| `CARGO_TARGET_DIR="$p/vector-target" /usr/bin/time -v cargo run --offline --locked --release --manifest-path tools/vector-bench/Cargo.toml -- 4` | Pass. At 4,096 × 1,024, scalar/AVX/four-thread AVX median 2499.5/588.5/190.9 µs. Full output in `extra1.log`. | 396080 KiB |

Here `p=/tmp/nc-baseline.wxmtVD`. Direct reruns of the ignored binaries with `--ignored --nocapture` measured 2.19–2.20 µs per repository create (117128–117356 KiB peak RSS); 660–665 ms to add 100,000 entries, 33–41 ms for a build, 80–82 ms to save 27,889,257 bytes, and 809–812 ms to reload (511240–511972 KiB process peak RSS).

`maturin sdist --out "$p/artifacts"` and `maturin build --locked --release --interpreter python3 --out "$p/artifacts"` passed. Installed the fresh wheel with `"$p/venv314/bin/python" -m pip install --no-index --no-deps "$p"/artifacts/*.whl` in a new environment created with `/usr/bin/python3.14 -m venv --system-site-packages "$p/venv314"`. With that environment first on PATH, `timeout 20s /usr/bin/time -v python -m pytest -q -p no:cacheprovider -o faulthandler_timeout=8 ../nutcracker-claude-code/tests` passed all 60 tests (17.37 s, 77788 KiB). The same command with `python/tests` timed out (124) at `test_async_why_missing`, after 21 passes and six skips on the progress line, with no final summary. Repeated with CPython 3.11 and a 40-second timeout using cached pytest on PYTHONPATH, with the same stall. The fresh wheel's extension loaded from the isolated environment.

The extracted sdist built successfully with `CARGO_TARGET_DIR="$p/source-target" CARGO_NET_OFFLINE=true maturin build --locked --release --interpreter "$p/venv/bin/python" --out "$p/from-source"`. Maturin rewrote the workspace to the extension dependency closure, omitting assembly, auth and ledger. Fresh and bundled Linux wheels both report 0.4.0 and have different SHA-256 values (fresh `bc0f224a69bef92895385aa2c60d3a30512365a3f425d04c619d601761f4a36a`, bundled `3441fdb85a7c14fdd4946268e380edd65048cecdc6f785f51877c03566958589`).
