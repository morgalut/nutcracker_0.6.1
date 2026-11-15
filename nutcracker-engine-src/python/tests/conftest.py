"""Friendly failure when tests are run from a source checkout without the compiled extension (audit PR-001)."""
import pytest

try:
    import nutcracker_ai._core  # noqa: F401
except ImportError:
    pytest.exit(
        "nutcracker_ai._core (the Rust extension) is not built. From the repository root run:\n"
        "    pip install maturin pytest && maturin develop --release\n"
        "then run pytest again. (Or install a wheel and run the tests from outside the source tree.)",
        returncode=2,
    )
