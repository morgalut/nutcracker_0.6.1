# Contributing

## Develop from a clean checkout (the only supported source workflow)
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install maturin pytest
maturin develop --release       # builds the Rust extension INTO python/nutcracker_ai; pytest cannot import without it
pytest -q
python evals/adversarial.py --out /tmp/adversarial.json   # structural safety evaluation, must exit 0
```
Running `pytest` before `maturin develop` stops with an explanation instead of three import errors.

## Before opening a PR
```bash
cargo fmt --all -- --check && cargo clippy --workspace --all-targets -- -D warnings && cargo test --workspace
python tools/release_gate.py source
python tools/check_architecture.py     # crate layer rules, see ../docs/ARCHITECTURE.md
```
A change that touches trust, wrapping, taint or quarantine needs a new case in `evals/adversarial.py` or `crates/application/context-manager/tests` and the numbers in `docs/evidence/` regenerated. A change to a provider adapter needs a validation against the SDK types (`python/tests/test_integrations.py`) and, for behaviour, a run of `python/tests/live` with your own keys.

## Release
Tag `vX.Y.Z`. The workflow builds wheels (Linux x86_64/aarch64, macOS arm64/x86_64, Windows), runs the release gate, installs every built wheel on its own platform for Python 3.10–3.13 and runs the tests, and only then publishes. Never publish from a developer machine.
