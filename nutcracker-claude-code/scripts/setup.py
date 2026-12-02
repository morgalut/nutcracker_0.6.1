#!/usr/bin/env python3
"""One-time setup: install the Nutcracker engine into its own venv, ${NUTCRACKER_HOME:-~/.nutcracker}/venv.

The plugin's hooks and MCP server find that venv by themselves (scripts/run.sh). Standard library only.
Installs `nutcracker-ai` from PyPI, or from the wheel bundled in engine_patch/ when it fits this platform.
"""
from __future__ import annotations

import os
import subprocess
import sys
import venv
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def check_engine(py: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(py), "-I", "-c", "import nutcracker_ai.outputs.processing, nutcracker_ai.outputs.store"],
        capture_output=True,
        text=True,
    )


def main() -> int:
    if sys.version_info < (3, 10):
        print(f"Nutcracker setup FAILED: needs Python 3.10 or newer, this is {sys.version.split()[0]}.")
        return 1
    home = Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker"))
    vdir = home / "venv"
    py = vdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists():
        print(f"creating {vdir} ...", flush=True)
        venv.EnvBuilder(with_pip=True, clear=False).create(vdir)
    # Ignore PYTHONPATH for both pip and the import check so setup only sees the target venv.
    cmd = [str(py), "-I", "-m", "pip", "install", "--quiet", "--upgrade", "--prefer-binary",
           "--find-links", str(PLUGIN_ROOT / "engine_patch")]
    print("installing the engine (nutcracker-ai) ...", flush=True)
    r = subprocess.run([*cmd, "nutcracker-ai"])
    if r.returncode != 0:
        print("Nutcracker setup FAILED: pip could not install nutcracker-ai for this platform. "
              "Build it from source (Rust + maturin): see the README, section 'Install'.")
        return 1
    check = check_engine(py)
    if check.returncode:
        # Older wheels can have the same version as the bundled wheel.
        retry = subprocess.run([*cmd, "--force-reinstall", "nutcracker-ai"])
        if retry.returncode == 0:
            check = check_engine(py)
    if check.returncode != 0:
        print("Nutcracker setup FAILED: installed, but the engine does not import or is too old for this plugin:\n"
              + check.stderr.strip()[-800:])
        return 1
    print(f"Nutcracker setup OK: engine installed in {vdir}. "
          "Restart Claude Code (or run /mcp to reconnect) so the nutcracker tools load.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
