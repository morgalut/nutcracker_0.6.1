#!/usr/bin/env python3
"""One-time setup: install the Nutcracker engine into its own venv, ${NUTCRACKER_HOME:-~/.nutcracker}/venv.

The plugin's hooks and MCP server find that venv by themselves (scripts/run.sh). Standard library only.
Installs `nutcracker-ai` from PyPI, or from the wheel bundled in engine_patch/ when it fits this platform.

`setup.py --check` changes nothing: it reports which Python the hooks use and whether the engine imports (/nutcracker:doctor).
"""
from __future__ import annotations

import json
import os
import json
import html
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import venv
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "morgalut/nutcracker_0.6.1"


def release_links() -> list[str]:
    """Use the plugin's own release, so an older PyPI engine cannot mask its runtime."""
    version = json.loads((PLUGIN_ROOT / ".claude-plugin/plugin.json").read_text())["version"]
    url = f"https://api.github.com/repos/{REPOSITORY}/releases/tags/plugin-v{version}"
    request = urllib.request.Request(url, headers={"User-Agent": "nutcracker-setup"})
    with urllib.request.urlopen(request, timeout=30) as response:
        release = json.load(response)
    prefix = f"https://github.com/{REPOSITORY}/releases/download/plugin-v{version}/"
    return [asset["browser_download_url"] for asset in release.get("assets", [])
            if asset.get("name", "").startswith("nutcracker_ai-")
            and asset["name"].endswith(".whl")
            and asset.get("browser_download_url", "").startswith(prefix)]


def install_engine(py: Path, *, force: bool = False) -> bool:
    cmd = [str(py), "-I", "-m", "pip", "install", "--quiet", "--upgrade", "--only-binary=:all:"]
    if force:
        cmd.append("--force-reinstall")
    # Try bundled wheels first: no index access or compiler needed.
    local = [*cmd, "--no-index", "--find-links", str(PLUGIN_ROOT / "engine_patch"), "nutcracker-ai"]
    installed = subprocess.run(local).returncode == 0
    if installed and check_engine(py).returncode == 0:
        return True
    if os.environ.get("PIP_NO_INDEX", "").lower() in {"1", "true", "yes", "on"}:
        return installed
    indexed = subprocess.run([*cmd, "nutcracker-ai"]).returncode == 0
    installed = installed or indexed
    if indexed and check_engine(py).returncode == 0:
        return True
    print("trying prebuilt packages from the GitHub release ...", flush=True)
    try:
        links = release_links()
        if not links:
            raise ValueError("this plugin release has no engine wheels")
        with tempfile.TemporaryDirectory(prefix="nutcracker-wheels-") as directory:
            index = Path(directory) / "index.html"
            index.write_text("\n".join(f'<a href="{html.escape(url, quote=True)}">wheel</a>' for url in links),
                             encoding="utf-8")
            # Replace even a same-version PyPI wheel when its runtime was too old.
            return subprocess.run([*cmd, "--force-reinstall", "--no-index", "--find-links", str(index),
                                   "nutcracker-ai"]).returncode == 0 or installed
    except (OSError, ValueError, KeyError) as error:
        print(f"GitHub packages unavailable: {error}", flush=True)
        return installed


def check_engine(py: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(py), "-I", "-c", "import nutcracker_ai.outputs.processing, nutcracker_ai.outputs.store"],
        capture_output=True,
        text=True,
    )


def venv_python(vdir: Path) -> Path:
    return vdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def launcher_python(vdir: Path) -> tuple[str | None, str]:
    if os.environ.get("NUTCRACKER_PYTHON"):
        return os.environ["NUTCRACKER_PYTHON"], "NUTCRACKER_PYTHON"
    for candidate in (vdir / "bin/python", vdir / "Scripts/python.exe"):
        if candidate.exists():
            return str(candidate), "setup venv"
    for command in (["python3"], ["python"], ["py", "-3"]):
        try:
            result = subprocess.run([*command, "-c", "import sys; assert sys.version_info >= (3,10); print(sys.executable)"],
                                    capture_output=True, text=True, timeout=15)
            if result.returncode == 0:
                return result.stdout.strip(), "Python on PATH (no setup venv yet)"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None, "no working Python on PATH"


def doctor() -> int:
    home = Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker")).expanduser().resolve()
    version = json.loads((PLUGIN_ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    print(f"plugin      nutcracker {version} at {PLUGIN_ROOT}")
    print(f"platform    {sys.platform} {platform.machine()}, setup Python {sys.version.split()[0]}")
    print(f"data dir    {home}")
    flags = [f"{key}={os.environ[key]}" for key in ("NUTCRACKER_DISABLE", "NUTCRACKER_WRAP_BASH", "NUTCRACKER_PYTHON")
             if key in os.environ]
    print(f"env flags   {', '.join(flags) or 'none'}")
    py, why = launcher_python(home / "venv")
    print(f"hook python {py or 'NOT FOUND'} ({why})")
    try:
        check = check_engine(Path(py)) if py else None
    except OSError as error:
        print(f"engine      could not launch Python: {error}")
        check = None
    if check is None or check.returncode:
        if check is not None:
            print("engine      not importable: " + (check.stderr.strip().splitlines() or ["unknown error"])[-1])
        print("Nutcracker doctor: PROBLEM: engine unavailable; run /nutcracker:setup, then restart the client. "
              "Setup needs a compatible bundled wheel, PyPI wheel, or matching GitHub plugin release.")
        return 1
    metadata = subprocess.run([py, "-I", "-c", "import importlib.metadata as m; print(m.version('nutcracker-ai'))"],
                              capture_output=True, text=True)
    print(f"engine      nutcracker-ai {metadata.stdout.strip() or 'source checkout'}")
    if os.environ.get("NUTCRACKER_DISABLE") == "1":
        print("Nutcracker doctor: OK, but disabled by NUTCRACKER_DISABLE=1.")
    else:
        print("Nutcracker doctor: OK: engine imports; eligible tool output can be stored and summarized.")
    return 0


def remember_python_on_windows(py: Path) -> None:
    """Let a fresh Windows client launch the Python MCP server without a python3 Store alias."""
    if os.environ.get("NUTCRACKER_PYTHON"):
        return
    result = subprocess.run(["setx", "NUTCRACKER_PYTHON", str(py)], capture_output=True, text=True)
    if result.returncode == 0:
        print(f"Saved NUTCRACKER_PYTHON={py}. Start Claude Code from a new terminal after setup.")
    else:
        print(f"Set NUTCRACKER_PYTHON={py} before launching Claude Code's MCP server.")


def check_engine(py: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(py), "-I", "-c", "import nutcracker_ai.outputs.processing, nutcracker_ai.outputs.store"],
        capture_output=True,
        text=True,
    )


def venv_python(vdir: Path) -> Path:
    return vdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def platform_hint() -> str:
    machine = platform.machine().lower()
    if sys.platform.startswith("linux") and machine in ("x86_64", "amd64"):
        return ""
    return (f" This machine is {sys.platform}/{machine}: the bundled wheel is Linux x86_64 only, so until nutcracker-ai "
            "is published for this platform, build it from source (Rust + maturin): see the plugin README, section 'Install'.")


def launcher_python(vdir: Path) -> tuple[str | None, str]:
    """The interpreter scripts/run.sh picks, in the same order, and why."""
    if os.environ.get("NUTCRACKER_PYTHON"):
        return os.environ["NUTCRACKER_PYTHON"], "NUTCRACKER_PYTHON"
    for candidate in (vdir / "bin/python", vdir / "Scripts/python.exe"):
        if candidate.exists():
            return str(candidate), "setup venv"
    found = shutil.which("python3") or shutil.which("python")
    return found, "python on PATH (no setup venv yet)"


def doctor() -> int:
    home = Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker"))
    try:
        version = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    except Exception:
        version = "unknown"
    print(f"plugin      nutcracker {version} at {PLUGIN_ROOT}")
    print(f"platform    {sys.platform} {platform.machine()}, setup Python {sys.version.split()[0]}")
    print(f"data dir    {home} (NUTCRACKER_HOME)")
    flags = [f"{k}={os.environ[k]}" for k in ("NUTCRACKER_DISABLE", "NUTCRACKER_WRAP_BASH", "NUTCRACKER_PYTHON") if k in os.environ]
    print(f"env flags   {', '.join(flags) or 'none'}")
    py, why = launcher_python(home / "venv")
    print(f"hook python {py or 'NOT FOUND'} ({why})")
    if not py:
        print("Nutcracker doctor: PROBLEM: no Python 3 found for the hooks. Install Python 3.10+ and run /nutcracker:setup.")
        return 1
    check = check_engine(Path(py))
    if check.returncode != 0:
        print("engine      not importable: " + (check.stderr.strip().splitlines() or ["?"])[-1])
        print("Nutcracker doctor: PROBLEM: the engine is missing, so large outputs are NOT summarized. "
              "Run /nutcracker:setup." + platform_hint())
        return 1
    engine_v = subprocess.run([py, "-I", "-c", "import importlib.metadata as m; print(m.version('nutcracker-ai'))"],
                              capture_output=True, text=True).stdout.strip() or "source checkout"
    print(f"engine      nutcracker-ai {engine_v}")
    if os.environ.get("NUTCRACKER_DISABLE") == "1":
        print("Nutcracker doctor: OK, but disabled by NUTCRACKER_DISABLE=1.")
        return 0
    print("Nutcracker doctor: OK: large tool output is being stored and summarized.")
    return 0


def main() -> int:
    if "--check" in sys.argv[1:]:
        return doctor()
    if sys.version_info < (3, 10):
        print(f"Nutcracker setup FAILED: needs Python 3.10 or newer, this is {sys.version.split()[0]}.")
        return 1
    home = Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker")).expanduser().resolve()
    vdir = home / "venv"
    py = venv_python(vdir)
    if not py.exists():
        print(f"creating {vdir} ...", flush=True)
        venv.EnvBuilder(with_pip=True, clear=False).create(vdir)
    # Ignore PYTHONPATH for both pip and the import check so setup only sees the target venv.
    print("installing the engine (nutcracker-ai) ...", flush=True)
    if not install_engine(py):
        print(f"Nutcracker setup FAILED: no usable prebuilt engine for {sys.platform}/{platform.machine()} "
              f"with Python {sys.version.split()[0]}. Check network access and the plugin's GitHub release assets. "
              "Python 3.10+ is required; supported release targets are Windows x64, macOS Intel/Apple Silicon, "
              "and Linux x64/ARM64. See the README, section 'Install'.")
        return 1
    check = check_engine(py)
    if check.returncode:
        # Older wheels can have the same version as the bundled wheel.
        if install_engine(py, force=True):
            check = check_engine(py)
    if check.returncode != 0:
        print("Nutcracker setup FAILED: installed, but the engine does not import or is too old for this plugin:\n"
              + check.stderr.strip()[-800:])
        return 1
    # Stable report path for terminal users, independent of plugin cache/release directories.
    shutil.copyfile(PLUGIN_ROOT / "scripts/nc_savings.py", home / "savings.py")
    shutil.copyfile(PLUGIN_ROOT / "scripts/nc_ledger.py", home / "nc_ledger.py")
    if os.name == "nt":
        remember_python_on_windows(py)
    print(f"Nutcracker setup OK: engine installed in {vdir}. "
          "Restart Claude Code (or run /mcp to reconnect) so the nutcracker tools load.")
    return 0


def remember_python_on_windows(py: Path) -> None:
    """Windows has no reliable `python3` on PATH (often only the Microsoft Store stub), and the MCP server is started
    as ${NUTCRACKER_PYTHON:-python3}. Save the venv's interpreter as a user environment variable."""
    if os.environ.get("NUTCRACKER_PYTHON") == str(py):
        return
    r = subprocess.run(["setx", "NUTCRACKER_PYTHON", str(py)], capture_output=True, text=True)
    if r.returncode == 0:
        print(f"set user environment variable NUTCRACKER_PYTHON={py} (new terminals see it; restart Claude Code "
              "from a new terminal)")
    else:
        print(f"could not set NUTCRACKER_PYTHON automatically; set it yourself to {py}")


if __name__ == "__main__":
    sys.exit(main())
