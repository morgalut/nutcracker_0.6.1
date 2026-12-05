#!/usr/bin/env python3
"""Install the public Nutcracker release for Claude Code, Codex, or OpenCode. Python 3.10+, no build tools."""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import shlex
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

REPOSITORY = "morgalut/nutcracker_0.6.1"


def get_json(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "nutcracker-installer"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def download_plugin(home: Path, version: str | None) -> Path:
    api = f"https://api.github.com/repos/{REPOSITORY}/releases"
    if version:
        release = get_json(f"{api}/tags/plugin-v{version}")
    else:
        releases = get_json(f"{api}?per_page=100")
        release = next((r for r in releases if r["tag_name"].startswith("plugin-v")
                        and not r.get("draft") and not r.get("prerelease")), None)
        if release is None:
            raise ValueError("No public plugin release exists yet. Publish a plugin-vX.Y.Z release first.")
    version = release["tag_name"].removeprefix("plugin-v")
    asset = next((a for a in release["assets"]
                  if a["name"] == f"nutcracker-claude-code-{version}.zip"), None)
    if asset is None:
        raise ValueError("The plugin release has no installation archive.")
    print(f"Downloading Nutcracker {version} ...", flush=True)
    url = asset["browser_download_url"]
    if not url.startswith(f"https://github.com/{REPOSITORY}/releases/download/"):
        raise ValueError("Unexpected release download URL")
    with urllib.request.urlopen(url, timeout=120) as response:
        content = response.read()
    releases_home = home / "releases"
    releases_home.mkdir(parents=True, exist_ok=True)
    # Separate directories keep a failed upgrade from overwriting a working installation.
    directory = Path(tempfile.mkdtemp(prefix=f"plugin-{version}-", dir=releases_home))
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        for item in archive.infolist():
            # ZipInfo.filename normalizes backslashes on Windows. Validate the raw archive name.
            name = item.orig_filename
            path = PurePosixPath(name)
            if (path.is_absolute() or ".." in path.parts or "\\" in name
                    or ":" in name or path.parts[:1] != ("nutcracker-claude-code",)):
                raise ValueError(f"Unexpected archive path: {name}")
        archive.extractall(directory)
    plugin = directory / "nutcracker-claude-code"
    manifest = json.loads((plugin / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    if manifest.get("version") != version:
        raise ValueError("The archive version does not match the release")
    for file in ("scripts/setup.py", "scripts/nc_exec.py", "scripts/nc_mcp.py", "scripts/nc_savings.py",
                 "scripts/nc_ledger.py", "codex/nutcracker/SKILL.md"):
        if not (plugin / file).is_file():
            raise ValueError(f"Incomplete release archive: missing {file}")
    return plugin


def run(*args: str, **kwargs) -> None:
    subprocess.run(list(args), check=True, **kwargs)


def install_claude(plugin: Path, cli: str, home: Path) -> None:
    # A stable local marketplace works without Git and tracks the downloaded release.
    marketplace = home / "marketplace"
    manifest = marketplace / ".claude-plugin" / "marketplace.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    # Marketplace source paths are relative. Keep previous copies until the new one is ready.
    version = json.loads((plugin / ".claude-plugin/plugin.json").read_text())["version"]
    source = marketplace / f"nutcracker-{version}"
    if not source.exists():
        shutil.copytree(plugin, source)
    # Use an absolute interpreter for the downloaded installation, including the current Windows terminal.
    mcp_path = source / ".mcp.json"
    mcp = json.loads(mcp_path.read_text(encoding="utf-8"))
    mcp["mcpServers"]["nutcracker"]["command"] = str(home / "venv" / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"))
    mcp_path.write_text(json.dumps(mcp, indent=2) + "\n", encoding="utf-8")
    manifest.write_text(json.dumps({
        "name": "nutcracker-download", "owner": {"name": "Nutcracker"},
        "plugins": [{"name": "nutcracker", "source": f"./{source.name}", "version": version}],
    }, indent=2), encoding="utf-8")
    run(cli, "plugin", "install", "nutcracker", "--marketplace", str(marketplace), "--scope", "user")
    run(cli, "plugin", "marketplace", "update", "nutcracker-download")
    run(cli, "plugin", "update", "nutcracker@nutcracker-download", "--scope", "user")


def install_codex(plugin: Path, cli: str, py: Path, home: Path) -> None:
    skill = Path.home() / ".agents" / "skills" / "nutcracker"
    template = (plugin / "codex/nutcracker/SKILL.md").read_text(encoding="utf-8")
    wrapper = plugin / "scripts/nc_exec.py"
    def quote(path: Path) -> str:
        value = path.as_posix()
        return "'" + value.replace("'", "''") + "'" if os.name == "nt" else shlex.quote(value)

    text = template.replace("@@PYTHON@@", quote(py)).replace(
        "@@WRAPPER@@", quote(wrapper)).replace("@@HOME@@", quote(home)).replace(
        "@@REPORT@@", quote(home / "savings.py"))
    if os.name == "nt":
        text = text.replace('```text\n', '```text\n& ')
    run(cli, "mcp", "add", "nutcracker", "--env", f"NUTCRACKER_HOME={home}", "--",
        str(py), "-X", "utf8", str(plugin / "scripts/nc_mcp.py"))
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=["auto", "both", "claude", "codex", "opencode"], default="auto",
                        help="default: configure every installed client")
    parser.add_argument("--version", help="install a specific public plugin release")
    parser.add_argument("--source", type=Path, help="use a local plugin directory instead of downloading")
    args = parser.parse_args(argv)
    if sys.version_info < (3, 10):
        parser.error("Python 3.10 or newer is required")
    clients = {name: shutil.which(name) for name in ("claude", "codex", "opencode")}
    selected = [name for name in clients if (args.client in ("auto", name) or (args.client == "both" and name != "opencode"))
                and (clients[name] or args.client != "auto")]
    missing = [name for name in selected if not clients[name]]
    if missing or not selected:
        parser.error("Install the requested client CLI first: " + ", ".join(missing or ["claude, codex, or opencode"]))
    if "claude" in selected and not shutil.which("sh"):
        parser.error("Claude Code's Nutcracker hooks need sh (on Windows, install Git for Windows and add Git Bash to PATH)")
    home = Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker")).expanduser().resolve()
    try:
        plugin = args.source.resolve() if args.source else download_plugin(home, args.version)
        run(sys.executable, "-X", "utf8", str(plugin / "scripts/setup.py"),
            env=dict(os.environ, NUTCRACKER_HOME=str(home), PYTHONUTF8="1"))
        py = home / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if "claude" in selected:
            install_claude(plugin, clients["claude"], home)
        if "opencode" in selected:
            run(clients["opencode"], "mcp", "add", "nutcracker", "--global", "--env", f"NUTCRACKER_HOME={home}",
                "--", str(py), "-X", "utf8", str(plugin / "scripts/nc_mcp.py"))
        if "codex" in selected:
            install_codex(plugin, clients["codex"], py, home)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        print(f"Nutcracker installation FAILED: {error}", file=sys.stderr)
        return 1
    print(f"Nutcracker installed for {', '.join(selected)}. Restart the client(s) to load it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
