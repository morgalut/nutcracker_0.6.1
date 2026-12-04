"""A copy of the plugin folder alone (no sibling engine sources) must fail open when the engine is missing or too old."""
import json
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SID = "3f9a2c1b-aaaa-bbbb-cccc-123456789abc"
OUTPUT = "".join(f"step {i}: compiling module_{i}.py ok\n" for i in range(3000))

# nutcracker_ai stand-ins, put on PYTHONPATH so they win over any installed engine.
ENGINES = {
    "missing": "raise ModuleNotFoundError(\"No module named 'nutcracker_ai'\", name='nutcracker_ai')\n",
    "old": "",  # imports fine, but has no `outputs` package
}


@pytest.fixture(params=sorted(ENGINES))
def plugin(request, tmp_path):
    scripts = tmp_path / "plugin" / "scripts"
    shutil.copytree(ROOT / "scripts", scripts, ignore=shutil.ignore_patterns("__pycache__"))
    package = tmp_path / "modules" / "nutcracker_ai"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(ENGINES[request.param])
    env = dict(os.environ, PYTHONPATH=str(package.parent), NUTCRACKER_HOME=str(tmp_path / "home"))
    for name in ("NUTCRACKER_DEBUG", "NUTCRACKER_DISABLE", "NUTCRACKER_WRAP_BASH"):
        env.pop(name, None)

    def run(script, *args, stdin="", **extra):
        p = subprocess.run([sys.executable, str(scripts / script), *args], input=stdin, capture_output=True,
                           text=True, env=dict(env, **extra), cwd=tmp_path, timeout=30)
        assert p.returncode == 0, p.stderr
        assert p.stderr == "", p.stderr
        return p.stdout

    return run


def test_session_start_still_shows_setup_note(plugin):
    out = json.loads(plugin("nc_hook.py", stdin=json.dumps({"session_id": SID, "hook_event_name": "SessionStart"})))
    assert "/nutcracker:setup" in out["systemMessage"]
    assert "hookSpecificOutput" not in out


@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_tool_hooks_leave_the_tool_alone(plugin, event):
    payload = {"session_id": SID, "hook_event_name": event, "tool_name": "Bash", "tool_use_id": "t1",
               "tool_input": {"command": "make build"}, "tool_response": {"stdout": OUTPUT, "stderr": ""}}
    assert plugin("nc_hook.py", stdin=json.dumps(payload)) == ""


@pytest.mark.parametrize("extra", [{}, {"NUTCRACKER_DISABLE": "1"}], ids=["enabled", "disabled"])
def test_wrapped_command_output_is_still_printed(plugin, tmp_path, extra):
    captured = tmp_path / "captured.out"
    captured.write_text(OUTPUT)
    assert plugin("nc_hook.py", "--emit", str(captured), SID, "t1", **extra) == OUTPUT


def test_mcp_server_starts_and_reports_tool_errors(plugin):
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "restore_context", "arguments": {"ref": "nc:3f9a2c1b:1"}}},
    ]
    stdout = plugin("nc_mcp.py", stdin="".join(json.dumps(r) + "\n" for r in requests))
    listed, called = (json.loads(line) for line in stdout.splitlines())
    assert [t["name"] for t in listed["result"]["tools"]] == ["restore_context", "grep_context", "search_context"]
    assert called["result"]["isError"] is True


def test_setup_rejects_an_installed_engine_without_outputs(tmp_path):
    home = tmp_path / "home"
    venv_dir = home / "venv"
    builder = venv.EnvBuilder()
    builder.create(venv_dir)
    python = builder.ensure_directories(venv_dir).env_exe
    site_packages = Path(subprocess.check_output(
        [python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True, timeout=30,
    ).strip())
    # Simulate a successful pip run that leaves the old package installed.
    (site_packages / "pip.py").write_text("raise SystemExit(0)\n")
    engine = site_packages / "nutcracker_ai"
    engine.mkdir()
    (engine / "__init__.py").write_text(ENGINES["old"])

    # A source copy with outputs on PYTHONPATH must not make the installed engine pass.
    source = tmp_path / "source" / "nutcracker_ai"
    outputs = source / "outputs"
    outputs.mkdir(parents=True)
    for module in (source / "__init__.py", outputs / "__init__.py",
                   outputs / "processing.py", outputs / "store.py"):
        module.touch()
    env = dict(os.environ, NUTCRACKER_HOME=str(home), PYTHONPATH=str(source.parent), PIP_NO_INDEX="1")
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "setup.py")],
                            capture_output=True, text=True, env=env, timeout=30)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "installed, but the engine does not import or is too old" in result.stdout
    assert "Nutcracker setup OK" not in result.stdout
