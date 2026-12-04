# Pre-restructure baseline

The filesystem snapshot includes uncommitted and untracked source. The DDD plan describes moves already present in the working tree. The earlier handoff reports 200 Rust passes and a release check failure. This run recorded 203 Rust passes and a passing release check. Both plugin manifests are at 0.8.0 and the engine is at 0.4.0.

Commands below ran from `/home/mor/Desktop/Nutcracker`, except for the maturin build, which ran from `/home/mor/Desktop/Nutcracker/nutcracker-engine-src`. To reuse the build, first run `cd /home/mor/Desktop/Nutcracker/nutcracker-engine-src` as its own call. A run from another directory was not recorded.

Verification pass: the snapshot checksum, Rust tests, formatting, Clippy and the three repository checks were reproduced (Cargo used its existing build cache). The two pytest commands were denied a permission prompt there, so their counts were not re-run. The pytest caches list 163 engine and 60 plugin test IDs, which matches the totals below but does not prove the pass results. Later headless steps need these two commands approved with `/allow`:

- `/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest` with the arguments shown under "Python test suites"
- `/usr/bin/timeout` wrapping that same interpreter

The multi-line `python -c` engine workaround below is a record of what ran. Headless command rules may reject it. Try the direct engine command first under a `timeout`: the asyncio stall may be specific to the environment that recorded this baseline (not verified).

## Source snapshot

```sh
/usr/bin/mkdir -p /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/pre-restructure
tar -C /home/mor/Desktop/Nutcracker --exclude=.git --exclude=./nutcracker-engine-src/target --exclude=./nutcracker-engine-src/dist --exclude=.venv --exclude=__pycache__ --exclude=./nutcracker-claude-code/ab_runs --exclude='*.zip' -czf /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/pre-restructure/source.tar.gz .
tar -tzf /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/pre-restructure/source.tar.gz
sha256sum /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/pre-restructure/source.tar.gz
```

Archive creation and listing both exited 0. The listing includes `nutcracker-engine-src/python/nutcracker_ai/outputs/` and `nutcracker-engine-src/crates/context-planner/` with their source files. SHA-256 is `3b65cecb5eff77f794605614d181665ce9edb92265d7c5f67baf7a143a864880`.

## Rust

```sh
cargo fmt --manifest-path /home/mor/Desktop/Nutcracker/nutcracker-engine-src/Cargo.toml --all -- --check
cargo clippy --manifest-path /home/mor/Desktop/Nutcracker/nutcracker-engine-src/Cargo.toml --workspace --all-targets --offline -- -D warnings
cargo test --manifest-path /home/mor/Desktop/Nutcracker/nutcracker-engine-src/Cargo.toml --workspace --exclude context-python --no-fail-fast --offline
```

Formatting and Clippy passed. The test command exited 0 with **203 passed, 0 failed, 2 ignored**. The ignored benchmarks were `bench_phases` and `bench_repo_create`. The workspace test command explicitly excluded `context-python`.

## Python wheel and test environment

```sh
python3 -m venv /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pip install pytest maturin
```

The virtual environment was created. The pip install exited 1 because the package index hostname could not be resolved. The offline build used the locally installed maturin. The wheel listing confirmed the native extension and the Python `outputs/` package. The wheel installed successfully into the test venv.

```sh
/home/mor/.local/bin/maturin build --release --offline -m /home/mor/Desktop/Nutcracker/nutcracker-engine-src/crates/context-python/Cargo.toml --out /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/wheels
python3 -m zipfile -l /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/wheels/nutcracker_ai-0.4.0-cp310-abi3-manylinux_2_34_x86_64.whl
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pip install --force-reinstall /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/wheels/nutcracker_ai-0.4.0-cp310-abi3-manylinux_2_34_x86_64.whl
```

The venv used CPython 3.11.16. Creating it with system site packages still left pytest unavailable under that interpreter. A venv-local path entry exposed the system pytest and its dependencies. The test interpreter reported pytest 9.0.2.

```sh
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m venv --system-site-packages /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -c 'from pathlib import Path; from sysconfig import get_path; Path(get_path("purelib"), "baseline-system-pytest.pth").write_text("/usr/lib/python3/dist-packages\n")'
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest --version
```

## Python test suites

```sh
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest -q -rs /home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests --ignore=/home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests/live
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest -q -rs /home/mor/Desktop/Nutcracker/nutcracker-claude-code/tests
/home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest --collect-only -q /home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests/live
```

- Engine suite with the loop wakeup below exited 0 with **158 passed, 0 failed, 5 skipped**. The five skips were optional integrations for `tokenizers`, `anthropic`, `openai`, `google.genai.types`, and `langchain_core`.
- Plugin suite exited 0 with **60 passed, 0 failed, 0 skipped**.
- Six live provider tests were collected separately and excluded from execution.

The direct engine command was interrupted after 21 passing tests. The isolated `test_audit_fixes.py::test_async_why_missing` reproduced the stall and timed out with exit 124. The traceback showed the asyncio loop waiting in its selector while the executor worker was idle. A standalone `asyncio.to_thread` call also timed out under both the venv interpreter and system Python. The exact cause of the missing event-loop wakeup was unverified.

```sh
/usr/bin/timeout 15s /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -m pytest -vv -o faulthandler_timeout=5 /home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests/test_audit_fixes.py::test_async_why_missing
/usr/bin/timeout 5s /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -c 'import asyncio; print(asyncio.run(asyncio.to_thread(lambda: 42)))'
/usr/bin/timeout 5s /usr/bin/python3 -c 'import asyncio; print(asyncio.run(asyncio.to_thread(lambda: 42)))'
```

The successful engine run used a 50 ms timer to wake each asyncio event loop in the pytest process. This was a test-runner workaround. Project source and the wheel contents were unmodified.

```sh
/usr/bin/timeout 90s /home/mor/Desktop/Nutcracker/nutcracker-engine-src/target/venv/bin/python -c 'import asyncio, pytest
class BaselineLoopPolicy(asyncio.DefaultEventLoopPolicy):
    def new_event_loop(self):
        loop = super().new_event_loop()
        def wake():
            loop.call_later(0.05, wake)
        loop.call_soon(wake)
        return loop
asyncio.set_event_loop_policy(BaselineLoopPolicy())
raise SystemExit(pytest.main())' -q -rs /home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests --ignore=/home/mor/Desktop/Nutcracker/nutcracker-engine-src/python/tests/live
```

## Repository checks

```sh
python3 /home/mor/Desktop/Nutcracker/tools/check_release.py
python3 /home/mor/Desktop/Nutcracker/tools/evidence.py --check
python3 /home/mor/Desktop/Nutcracker/nutcracker-engine-src/tools/release_gate.py source
```

All three exited 0. The release check reported plugin 0.8.0 and engine 0.4.0, the evidence index was up to date, and the source release gate passed.
