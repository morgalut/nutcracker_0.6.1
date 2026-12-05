"""Public distribution: native wheel installation, Codex capture, and client registration."""
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import venv
import zipfile
from types import SimpleNamespace

import pytest

PLUGIN = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def native_wheel():
    from pip._vendor.packaging.tags import sys_tags
    from pip._vendor.packaging.utils import parse_wheel_filename
    tags = set(sys_tags())
    wheel = next((w for w in (PLUGIN / "engine_patch").glob("*.whl")
                  if parse_wheel_filename(w.name)[3] & tags), None)
    if wheel is None:
        pytest.skip("a native wheel is required (provided by release CI)")
    return wheel


def test_setup_github_fallback_installs_a_native_wheel(tmp_path, monkeypatch):
    wheel = native_wheel()
    setup = load_module("distribution_setup", PLUGIN / "scripts/setup.py")
    plugin = tmp_path / "plugin"
    (plugin / "engine_patch").mkdir(parents=True)
    monkeypatch.setattr(setup, "PLUGIN_ROOT", plugin)
    monkeypatch.delenv("PIP_NO_INDEX", raising=False)
    monkeypatch.setenv("PIP_DISABLE_PIP_VERSION_CHECK", "1")
    venv_dir = tmp_path / "venv"
    venv.EnvBuilder(with_pip=True).create(venv_dir)
    py = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    real_run = subprocess.run
    attempted = []

    def pip_run(command, **kwargs):
        if "pip" in command:
            attempted.append(command)
            if "--no-index" not in command:
                return subprocess.CompletedProcess(command, 1)  # PyPI unavailable
        return real_run(command, **kwargs)

    monkeypatch.setattr(setup.subprocess, "run", pip_run)
    monkeypatch.setattr(setup, "release_links", lambda: [wheel.as_uri()])
    assert setup.install_engine(py)
    assert setup.check_engine(py).returncode == 0
    assert len(attempted) == 3  # bundled, PyPI, release


def test_codex_wrapper_preserves_exit_code_and_retrieves_full_output(tmp_path):
    home = tmp_path / "custom home"
    script = "print('\\n'.join(f'build module_{i}: ok' for i in range(5000))); raise SystemExit(7)"
    captured = subprocess.run([sys.executable, "-X", "utf8", str(PLUGIN / "scripts/nc_exec.py"),
                               "--home", str(home), "--", sys.executable, "-c", script],
                              cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert captured.returncode == 7, captured.stderr
    assert len(captured.stdout) < 10000
    ref = captured.stdout.split("Full output stored as ")[1].split(".\n")[0]
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "restore_context", "arguments": {"ref": ref, "start_line": 4999, "end_line": 5000}}}
    restored = subprocess.run([sys.executable, str(PLUGIN / "scripts/nc_mcp.py")],
                              input=json.dumps(request) + "\n", capture_output=True, text=True,
                              env=dict(os.environ, NUTCRACKER_HOME=str(home)), timeout=30)
    reply = json.loads(restored.stdout)
    assert not reply["result"]["isError"]
    assert "build module_4999: ok" in reply["result"]["content"][0]["text"]
    report = json.loads(subprocess.check_output([
        sys.executable, str(PLUGIN / "scripts/nc_savings.py"), "--home", str(home), "--client", "codex", "--json",
    ], text=True))
    assert report["outputs_shortened"] == 1
    assert report["estimated_tokens_removed"] > 10000
    assert report["retrieval_chars"] > 0


@pytest.mark.parametrize("code", [0, 3])
def test_codex_wrapper_passes_small_output_and_status_unchanged(tmp_path, code):
    result = subprocess.run([sys.executable, str(PLUGIN / "scripts/nc_exec.py"), "--home", str(tmp_path),
                             "--", sys.executable, "-c", f"print('hello'); raise SystemExit({code})"],
                            capture_output=True)
    assert result.returncode == code
    assert result.stdout.replace(b"\r\n", b"\n") == b"hello\n"


def test_installer_configures_both_clients_and_keeps_paths_with_spaces(tmp_path, monkeypatch):
    native_wheel()
    installer = load_module("distribution_installer", PLUGIN.parent / "install.py")
    home = tmp_path / "Nutcracker home"
    user = tmp_path / "user home"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: user))
    monkeypatch.setenv("NUTCRACKER_HOME", str(home))
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setattr(installer.shutil, "which", lambda name: name)
    commands = []

    def run(*args, **kwargs):
        if args[0] == sys.executable:
            subprocess.run(list(args), check=True, **kwargs)
        else:
            commands.append(args)

    monkeypatch.setattr(installer, "run", run)
    assert installer.main(["--client", "both", "--source", str(PLUGIN)]) == 0
    assert [command[0] for command in commands] == ["claude", "claude", "claude", "codex"]
    manifest = json.loads((home / "marketplace/.claude-plugin/marketplace.json").read_text())
    source = home / "marketplace" / manifest["plugins"][0]["source"]
    assert (source / "hooks/hooks.json").is_file()
    skill = (user / ".agents/skills/nutcracker/SKILL.md").read_text(encoding="utf-8")
    assert "@@" not in skill
    assert "Nutcracker home" in skill
    # Both integrations share the same venv and explicit custom data directory.
    assert f"NUTCRACKER_HOME={home}" in commands[-1]
    assert str(PLUGIN / "scripts/nc_mcp.py") in commands[-1]
    # The stable report installed by setup runs in isolation, outside the plugin source tree.
    report = subprocess.run([sys.executable, "-I", str(home / "savings.py"), "--home", str(home), "--json"],
                            capture_output=True, text=True, cwd=tmp_path)
    assert report.returncode == 0, report.stderr
    assert json.loads(report.stdout)["outputs_shortened"] == 0


@pytest.mark.parametrize("filename", ["../outside", "/absolute", "nutcracker-claude-code/../../escape",
                                          "nutcracker-claude-code/C:/escape", "nutcracker-claude-code\\escape"])
@pytest.mark.parametrize("normalize_backslashes", [False, True])
def test_download_rejects_archive_paths_outside_plugin(tmp_path, monkeypatch, filename, normalize_backslashes):
    installer = load_module("archive_installer", PLUGIN.parent / "install.py")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as output:
        # Passing a string would normalize backslashes before writing on Windows.
        entry = zipfile.ZipInfo()
        entry.filename = filename
        output.writestr(entry, "bad")
    if normalize_backslashes:
        # Exercise Windows ZipInfo parsing even when this regression test runs on POSIX.
        monkeypatch.setattr(installer.zipfile, "os", SimpleNamespace(**{**vars(os), "sep": "\\"}))
    monkeypatch.setattr(installer, "get_json", lambda url: {"tag_name": "plugin-v1.0.0", "assets": [{
        "name": "nutcracker-claude-code-1.0.0.zip",
        "browser_download_url": f"https://github.com/{installer.REPOSITORY}/releases/download/plugin-v1.0.0/plugin.zip"}]})
    monkeypatch.setattr(installer.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(archive.getvalue()))
    with pytest.raises(ValueError, match="archive path"):
        installer.download_plugin(tmp_path, "1.0.0")


def test_opencode_registration_starts_mcp_from_another_directory(tmp_path, monkeypatch):
    native_wheel()
    installer = load_module("opencode_installer", PLUGIN.parent / "install.py")
    home = tmp_path / "Nutcracker home"
    monkeypatch.setenv("NUTCRACKER_HOME", str(home))
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setattr(installer.shutil, "which", lambda name: name if name == "opencode" else None)
    registered = []

    def run(*args, **kwargs):
        if args[0] == "opencode":
            registered.append(args)
        else:
            subprocess.run(args, check=True, **kwargs)

    monkeypatch.setattr(installer, "run", run)
    assert installer.main(["--source", str(PLUGIN)]) == 0
    command, = registered
    assert command[:8] == ("opencode", "mcp", "add", "nutcracker", "--global", "--env", f"NUTCRACKER_HOME={home}", "--")
    response = subprocess.run(command[8:], cwd=tmp_path, check=True, capture_output=True, text=True,
                              input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n')
    assert "restore_context" in [tool["name"] for tool in json.loads(response.stdout)["result"]["tools"]]
