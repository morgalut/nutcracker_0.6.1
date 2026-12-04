"""End-to-end tests: run the hook and the MCP server as Claude Code would (subprocesses, JSON on stdio)."""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "scripts" / "nc_hook.py"
MCP = ROOT / "scripts" / "nc_mcp.py"
SID = "3f9a2c1b-aaaa-bbbb-cccc-123456789abc"
# Hooks run in Git Bash on Windows; on CI runners plain `bash` can be WSL's, and `python3` may not exist.
_GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")
BASH = str(_GIT_BASH) if os.name == "nt" and _GIT_BASH.exists() else "bash"
PY = shlex.quote(Path(sys.executable).as_posix())
posix_only = pytest.mark.skipif(os.name == "nt", reason="fake interpreters are POSIX shell scripts")


@pytest.fixture()
def env(tmp_path):
    e = dict(os.environ, NUTCRACKER_HOME=str(tmp_path), NUTCRACKER_DEBUG="1")
    return e


def run_hook(env, payload):
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
    assert p.returncode == 0, p.stderr
    assert p.stderr == "", p.stderr
    return json.loads(p.stdout) if p.stdout.strip() else None


def big_log(n=3000):
    lines = [f"step {i}: compiling module_{i}.py ok" for i in range(1, n + 1)]
    lines[1499] = "step 1500: ERROR ImportError: cannot import name 'frobnicate' from utils (src/utils.py:88)"
    return "\n".join(lines)


def bash_payload(stdout, tool="Bash", tool_use_id="toolu_1"):
    return {
        "session_id": SID, "hook_event_name": "PostToolUse", "tool_name": tool, "tool_use_id": tool_use_id,
        "tool_input": {"command": "make build"}, "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False},
    }


def mcp_session(env, requests):
    lines = "\n".join(json.dumps(r) for r in requests) + "\n"
    p = subprocess.run([sys.executable, str(MCP)], input=lines, capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
    assert p.returncode == 0, p.stderr
    return [json.loads(l) for l in p.stdout.splitlines()]


def call(i, name, **arguments):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def test_output_over_engine_entry_limit_is_stored_in_parts(env, tmp_path):
    # The engine refuses entries over 1 MiB; before 0.6.2 such output was silently passed through with no gist.
    lines = [f"2026-11-15 INFO svc-{i % 9} request id={i} took {i % 90}ms status=200" for i in range(45000)]
    lines[40000] = "2026-11-15 ERROR svc-4 payment failed code=E4217 order=88231"
    text = "\n".join(lines)
    assert len(text.encode()) > 2_500_000
    out = run_hook(env, {**bash_payload(text), "tool_input": {"command": "cat-free log dump"}})
    gist = out["hookSpecificOutput"]["updatedToolOutput"]
    assert "This is a GIST" in gist and "E4217" in gist and len(gist) < 10_000
    ref = gist.split("Full output stored as ")[1].split(".\n")[0]
    assert len(json.loads((tmp_path / "claude-code" / f"{SID}.parts.json").read_text())[ref.split(":")[2]]) == 3
    r = mcp_session(env, [call(1, "grep_context", ref=ref, pattern="E4217", context=0),
                          call(2, "restore_context", ref=ref, start_line=44999, end_line=45000)])
    assert "40001: 2026-11-15 ERROR svc-4 payment failed code=E4217" in r[0]["result"]["content"][0]["text"]
    assert f"[{ref} lines 44999-45000 of 45000]" in r[1]["result"]["content"][0]["text"]


def test_search_hit_in_a_later_part_names_the_whole_output(env, tmp_path):
    # A search hit can land in a continuation part of a split output; its ref must restore the whole output.
    lines = [f"2026-11-15 INFO svc-{i % 9} request id={i} took {i % 90}ms status=200" for i in range(45000)]
    lines[44000] = "2026-11-15 ERROR svc-4 quokkafailure in settlement batch zebrafinch"
    out = run_hook(env, {**bash_payload("\n".join(lines)), "tool_input": {"command": "dump all"}})
    ref = out["hookSpecificOutput"]["updatedToolOutput"].split("Full output stored as ")[1].split(".\n")[0]
    parts = json.loads((tmp_path / "claude-code" / f"{SID}.parts.json").read_text())[ref.split(":")[2]]
    assert len(parts) == 3
    r = mcp_session(env, [call(1, "search_context", query="quokkafailure zebrafinch")])
    text = r[0]["result"]["content"][0]["text"]
    assert ref in text, text
    assert all(f"nc:{ref.split(':')[1]}:{p}  " not in text for p in parts[1:]), text
    r = mcp_session(env, [call(2, "restore_context", ref=f"nc:{ref.split(':')[1]}:{parts[2]}", start_line=1, end_line=1)])
    assert "of 45000]" in r[0]["result"]["content"][0]["text"]  # even a part's own id restores the whole output


def test_mcp_server_reports_the_plugin_version(env):
    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    r = mcp_session(env, [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}])
    assert r[0]["result"]["serverInfo"] == {"name": "nutcracker", "version": version}


PROBE = """
import os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
if os.name == "nt":
    import msvcrt
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1); print("free")
    except OSError:
        print("held")
else:
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); print("free")
    except OSError:
        print("held")
"""


def test_lock_is_exclusive_and_released(tmp_path, monkeypatch):
    monkeypatch.setenv("NUTCRACKER_HOME", str(tmp_path))
    sys.path.insert(0, str(ROOT / "scripts"))
    import nc_store

    path = nc_store.session_path(SID)
    lock = str(path.with_suffix(".lock"))
    probe = lambda: subprocess.run([sys.executable, "-c", PROBE, lock], capture_output=True, text=True, timeout=30).stdout.strip()  # noqa: E731
    with nc_store.locked(path):
        assert probe() == "held"  # another process cannot take it while we hold it
    assert probe() == "free"  # released on exit


def test_split_parts_roundtrip():
    sys.path.insert(0, str(ROOT / "scripts"))
    import nc_store

    for text in ["a\n" * 10, "x" * 2500 + "\n" + "é" * 900 + "\nend", "line\n" * 700 + "no newline at end"]:
        parts = nc_store.split_parts(text, limit=1000)
        assert "".join(parts) == text and all(len(p.encode()) <= 1000 for p in parts)


def test_small_output_passes_through(env, tmp_path):
    assert run_hook(env, bash_payload("hello\nworld")) is None
    assert not list((tmp_path / "claude-code").glob("*.json"))  # store untouched


def test_skipped_tools_pass_through(env):
    for tool in ("Read", "Edit", "mcp__plugin_nutcracker_nutcracker__restore_context"):
        assert run_hook(env, bash_payload(big_log(), tool=tool)) is None


def test_large_output_replaced_with_gist_and_ref(env, tmp_path):
    text = big_log()
    out = run_hook(env, bash_payload(text))
    rep = out["hookSpecificOutput"]["updatedToolOutput"]
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "nc:3f9a2c1b:" in rep
    assert "L1500 ERR: step 1500: ERROR ImportError" in rep      # error from the middle survives
    assert "step 3000" in rep and "step 1 " not in rep[:0]       # tail kept
    assert len(rep) < len(text) / 10                              # real saving
    stored = tmp_path / "claude-code" / f"{SID}.json"
    assert stored.exists() and (os.name == "nt" or (stored.stat().st_mode & 0o777) == 0o600)  # no POSIX modes on Windows


def test_mcp_restore_grep_search(env):
    text = big_log()
    rep = run_hook(env, bash_payload(text))["hookSpecificOutput"]["updatedToolOutput"]
    ref = rep.split("stored as ")[1].split(".")[0]
    replies = mcp_session(env, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        call(3, "restore_context", ref=ref, start_line=1499, end_line=1501),
        call(4, "grep_context", ref=ref, pattern="importerror", context=1),
        call(5, "search_context", query="frobnicate utils"),
        call(6, "restore_context", ref="nc:deadbeef:1"),
        call(7, "restore_context", ref=ref),
    ])
    by_id = {r["id"]: r for r in replies}
    assert len(replies) == 7  # no reply to the notification
    assert by_id[1]["result"]["protocolVersion"] == "2025-06-18"
    assert {t["name"] for t in by_id[2]["result"]["tools"]} == {"restore_context", "grep_context", "search_context"}
    r3 = by_id[3]["result"]["content"][0]["text"]
    assert "1500: step 1500: ERROR ImportError" in r3 and "lines 1499-1501 of 3000" in r3
    r4 = by_id[4]["result"]["content"][0]["text"]
    assert "[1 matches]" in r4 and "1500: step 1500" in r4 and "1499- step 1499" in r4
    r5 = by_id[5]["result"]["content"][0]["text"]
    assert ref in r5
    assert by_id[6]["result"]["isError"] is True
    r7 = by_id[7]["result"]["content"][0]["text"]
    assert "truncated at 20,000 chars" in r7


def test_parallel_hooks_do_not_lose_entries(env):
    procs = [
        subprocess.Popen([sys.executable, str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        for _ in range(6)
    ]
    for i, p in enumerate(procs):
        p.stdin.write(json.dumps(bash_payload(big_log(2000) + f"\nunique_marker_{i}", tool_use_id=f"toolu_{i}")))
        p.stdin.close()
    refs = []
    for p in procs:
        out = json.loads(p.stdout.read())
        p.wait()
        refs.append(out["hookSpecificOutput"]["updatedToolOutput"].split("stored as ")[1].split(".")[0])
    assert len(set(refs)) == 6
    replies = mcp_session(env, [call(i, "grep_context", ref=r, pattern=f"unique_marker_{i}$") for i, r in enumerate(refs)])
    for r in replies:
        assert "[1 matches]" in r["result"]["content"][0]["text"], r


def test_repeated_tool_use_id_is_still_stored(env):
    a = run_hook(env, bash_payload(big_log() + "\nfirst", tool_use_id="same"))
    b = run_hook(env, bash_payload(big_log() + "\nsecond", tool_use_id="same"))
    ra = a["hookSpecificOutput"]["updatedToolOutput"].split("stored as ")[1].split(".")[0]
    rb = b["hookSpecificOutput"]["updatedToolOutput"].split("stored as ")[1].split(".")[0]
    assert ra != rb
    replies = mcp_session(env, [call(1, "grep_context", ref=rb, pattern="^second$")])
    assert "[1 matches]" in replies[0]["result"]["content"][0]["text"]


def test_broken_input_fails_open(env):
    p = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True, text=True, env=dict(env, NUTCRACKER_DEBUG="0"))
    assert p.returncode == 0 and p.stdout == ""


def test_session_start_prunes_old(env, tmp_path):
    run_hook(env, bash_payload(big_log()))
    f = tmp_path / "claude-code" / f"{SID}.json"
    os.utime(f, (0, 0))
    assert run_hook(env, {"session_id": SID, "hook_event_name": "SessionStart", "source": "startup"}) is None
    assert not f.exists()


def wrap(env, cmd, tool_use_id="toolu_w1", **extra):
    payload = {"session_id": SID, "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": tool_use_id,
               "tool_input": {"command": cmd, "description": "d", **extra}}
    out = run_hook(env, payload)
    return out


def test_pre_tool_use_wrapper_keeps_semantics(env, tmp_path):
    out = wrap(env, PY + " -c \"import sys\nfor i in range(20000): print('line', i)\nprint('ERROR boom', file=sys.stderr)\nsys.exit(3)\"")
    hso = out["hookSpecificOutput"]
    assert set(hso) == {"hookEventName", "updatedInput"}  # never a permissionDecision: permissions stay in charge
    assert hso["updatedInput"]["description"] == "d"
    script = hso["updatedInput"]["command"] + '\necho "rc=$?"\n'
    script += wrap(env, "mkdir -p sub && cd sub", "toolu_w2")["hookSpecificOutput"]["updatedInput"]["command"] + '\necho "pwd=$(basename $(pwd))"\n'
    script += wrap(env, "echo small; echo err >&2", "toolu_w3")["hookSpecificOutput"]["updatedInput"]["command"] + "\n"
    r = subprocess.run([BASH, "-c", script], cwd=tmp_path, capture_output=True, text=True, env=env)
    lines = r.stdout.splitlines()
    assert "[nutcracker] Bash output was" in r.stdout and "ERROR boom" in r.stdout
    assert "rc=3" in lines and "pwd=sub" in lines and lines[-2:] == ["small", "err"]
    assert not list((tmp_path / "claude-code").glob(".out-*"))  # temp output removed


def test_pre_tool_use_wrapper_survives_exit(env, tmp_path):
    # `exit` inside the command used to end the shell before the output was printed: the model saw nothing.
    cmd = wrap(env, "echo before-exit; exit 4", "toolu_x1")["hookSpecificOutput"]["updatedInput"]["command"]
    r = subprocess.run([BASH, "-c", cmd], cwd=tmp_path, capture_output=True, text=True, env=env)
    assert r.stdout.splitlines() == ["before-exit"] and r.returncode == 4
    assert not list((tmp_path / "claude-code").glob(".out-*"))


def test_pre_tool_use_skips_background_and_already_wrapped(env):
    assert run_hook(env, {"session_id": SID, "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": "t",
                          "tool_input": {"command": "sleep 100", "run_in_background": True}}) is None
    wrapped = wrap(env, "echo hi")["hookSpecificOutput"]["updatedInput"]["command"]
    assert wrap(env, wrapped, "toolu_again") is None
    post = run_hook(env, {**bash_payload("x" * 90000), "tool_input": {"command": wrapped}})
    assert post is None  # PostToolUse does not shrink twice


def test_disabled_wrapper_still_prints_output(env, tmp_path):
    cmd = wrap(env, PY + " -c \"print('y' * 50000)\"")["hookSpecificOutput"]["updatedInput"]["command"]
    r = subprocess.run([BASH, "-c", cmd], cwd=tmp_path, capture_output=True, text=True, env=dict(env, NUTCRACKER_DISABLE="1"))
    assert r.stdout.strip() == "y" * 50000


@pytest.mark.parametrize("count_format", ["%s", "%8s"])
def test_rerun_of_same_command_returns_delta(env, tmp_path, count_format):
    (tmp_path / "issues.txt").write_text("\n".join(f"src/m{i}.py:{i}: W001 unused variable tmp_{i} in function body" for i in range(600)) + "\n")
    cmd = (PY + " -c \"print(open('issues.txt').read(), end='')\"; "
           + "printf 'found " + count_format + " issues\\n' \"$(wc -l < issues.txt)\"")
    first = wrap(env, cmd, "toolu_d1")["hookSpecificOutput"]["updatedInput"]["command"]
    r1 = subprocess.run([BASH, "-c", first], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env=env).stdout
    assert "This is a GIST" in r1
    lines = (tmp_path / "issues.txt").read_text().splitlines()
    (tmp_path / "issues.txt").write_text("\n".join(lines[50:] + ["src/new.py:1: E999 syntax error"]) + "\n")
    second = wrap(env, cmd, "toolu_d2")["hookSpecificOutput"]["updatedInput"]["command"]
    r2 = subprocess.run([BASH, "-c", second], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env=env).stdout
    assert "compared with the previous run" in r2
    assert "50 lines gone" in r2 or "51 lines gone" in r2
    assert "+ src/new.py:1: E999 syntax error" in r2
    assert re.search(r"found\s+551 issues", r2)  # BSD wc pads its count; preserve the real tool output.
    assert len(r2) < 4000


def test_unique_error_keeps_following_lines(env):
    lines = [f"ok {i}" for i in range(3000)]
    lines[1500:1500] = ["Traceback (most recent call last):", '  File "calc/mod_7.py", line 6, in discount', "ZeroDivisionError: division by zero"]
    rep = run_hook(env, bash_payload("\n".join(lines)))["hookSpecificOutput"]["updatedToolOutput"]
    assert 'File "calc/mod_7.py", line 6' in rep and "ZeroDivisionError" in rep


def test_file_display_and_code_pass_through_below_persist_limit(env, tmp_path):
    code = "\n".join(f"def f{i}(x):\n    if x > {i}:\n        return x * {i}\n    return 0\n" for i in range(300))
    (tmp_path / "big.py").write_text(code)  # ~20 KB of code
    for i, cmd in enumerate(["cat big.py", PY + " -c \"print(open('big.py').read())\"", "sed -n 1,2000p big.py"]):
        w = wrap(env, cmd, f"toolu_c{i}")["hookSpecificOutput"]["updatedInput"]["command"]
        out = subprocess.run([BASH, "-c", w], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env=env).stdout
        assert "[nutcracker]" not in out and out.startswith("def f0(x):"), cmd


def test_huge_file_display_is_still_summarized(env, tmp_path):
    (tmp_path / "huge.log").write_text("\n".join(f"2026-11-14 INFO req={i:06d} status=200" for i in range(4000)))  # ~160 KB
    w = wrap(env, "cat huge.log", "toolu_h1")["hookSpecificOutput"]["updatedInput"]["command"]
    out = subprocess.run([BASH, "-c", w], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env=env).stdout
    assert "[nutcracker]" in out and len(out) < 5000  # beats Claude Code's own 2 KB preview of the first lines


# --- install flow (0.7): launcher, missing-engine notice, setup -------------------------------------------------

RUN_SH = ROOT / "scripts" / "run.sh"


def _fake_python(path, tag):
    path.write_text(f'#!/bin/sh\necho "{tag} $*"\n')
    path.chmod(0o755)
    return path


@posix_only
def test_launcher_prefers_env_then_setup_venv(tmp_path):
    base = {k: v for k, v in os.environ.items() if k != "NUTCRACKER_PYTHON"}
    home = tmp_path / "nchome"
    (home / "venv" / "bin").mkdir(parents=True)
    _fake_python(home / "venv" / "bin" / "python", "VENV")
    env_py = _fake_python(tmp_path / "envpy", "ENV")
    run = lambda e: subprocess.run(["sh", str(RUN_SH), "nc_hook.py", "a1"], capture_output=True, text=True, env=e).stdout.split()
    assert run(dict(base, NUTCRACKER_HOME=str(home), NUTCRACKER_PYTHON=str(env_py)))[:1] == ["ENV"]
    out = run(dict(base, NUTCRACKER_HOME=str(home)))
    assert out[0] == "VENV" and out[1].endswith("scripts/nc_hook.py") and out[2] == "a1"
    out = run(dict(base, NUTCRACKER_HOME=str(tmp_path / "empty")))  # no venv: falls back to python3
    assert out == [] or out[0] not in ("ENV", "VENV")


def test_launcher_passes_stdin_through(env):
    p = subprocess.run([BASH, str(RUN_SH), "nc_hook.py"], input=json.dumps({"hook_event_name": "Other"}),
                       capture_output=True, text=True, env=dict(env, NUTCRACKER_PYTHON=sys.executable))
    assert p.returncode == 0 and p.stdout == ""


def _broken_engine_env(env, tmp_path):
    fake = tmp_path / "fake_mods"
    fake.mkdir()
    (fake / "nutcracker_ai.py").write_text("raise ImportError('engine missing (test)')\n")
    return dict(env, PYTHONPATH=str(fake))


def test_session_start_tells_user_when_engine_missing(env, tmp_path):
    e = _broken_engine_env(env, tmp_path)
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"session_id": SID, "hook_event_name": "SessionStart"}),
                       capture_output=True, text=True, env=e, timeout=30)
    out = json.loads(p.stdout)
    assert "not installed" in out["systemMessage"] and "/nutcracker:setup" in out["systemMessage"]
    assert "hookSpecificOutput" not in out  # nothing added to the model's context
    assert run_hook(env, {"session_id": SID, "hook_event_name": "SessionStart"}) is None  # engine present: silent


def test_no_bash_wrap_without_engine(env, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import importlib.util
    import nc_hook

    payload = {"session_id": SID, "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": "t",
               "tool_input": {"command": "echo hi"}}
    assert nc_hook.pre_tool_use(payload) is not None
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "nutcracker_ai" else real(name, *a))
    assert nc_hook.pre_tool_use(payload) is None


def test_setup_installs_engine_into_its_own_venv(tmp_path):
    # CI adds a native wheel on every release platform. Local source copies may have only Linux's wheel.
    from pip._vendor.packaging.tags import sys_tags
    from pip._vendor.packaging.utils import parse_wheel_filename

    tags = set(sys_tags())
    wheels = [w for w in (ROOT / "engine_patch").glob("nutcracker_ai-*.whl")
              if parse_wheel_filename(w.name)[3] & tags]
    if not wheels:
        pytest.skip("no bundled wheel for this platform")
    # A same-version engine visible to the launcher must not satisfy pip in the new venv.
    wheel = wheels[0]
    version = wheel.name.split("-")[1]
    host_site = tmp_path / "host_site"
    dist_info = host_site / f"nutcracker_ai-{version}.dist-info"
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(f"Name: nutcracker-ai\nVersion: {version}\n")
    e = dict(os.environ, NUTCRACKER_HOME=str(tmp_path), PIP_NO_INDEX="1", PYTHONPATH=str(host_site))
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "setup.py")], capture_output=True, text=True, env=e, timeout=600)
    if "Nutcracker setup OK" not in p.stdout and ("anthropic" in p.stdout + p.stderr or "No matching" in p.stdout + p.stderr):
        pytest.skip("engine dependencies need network")
    assert "Nutcracker setup OK" in p.stdout, p.stdout + p.stderr
    assert (tmp_path / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")).exists()


# --- Claude knows the plugin; clients can diagnose it -------------------------------------------------------------

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}


def test_mcp_initialize_describes_plugin_and_reports_plugin_version(env):
    (reply,) = mcp_session(env, [INIT])
    result = reply["result"]
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    assert result["serverInfo"]["version"] == manifest["version"]
    text = result["instructions"]
    for needle in ("[nutcracker]", "nc:", "grep_context", "restore_context", "/nutcracker:setup", "/nutcracker:doctor"):
        assert needle in text


def _frontmatter(path):
    text = path.read_text()
    assert text.startswith("---\n"), path
    head = text.split("---\n", 2)[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines()), text


def test_guide_skill_and_commands_are_well_formed():
    meta, text = _frontmatter(ROOT / "skills" / "guide" / "SKILL.md")
    assert meta["name"] == "guide" and "Nutcracker" in meta["description"]
    commands = {p.stem for p in (ROOT / "commands").glob("*.md")}
    assert {"setup", "doctor", "quick"} <= commands
    for cmd in __import__("re").findall(r"/nutcracker:([a-z-]+)", text):
        assert cmd in commands, f"skill mentions /nutcracker:{cmd}, which does not exist"
    for p in (ROOT / "commands").glob("*.md"):
        assert "description" in _frontmatter(p)[0], p


def _doctor(env):
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "setup.py"), "--check"],
                       capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout.strip().splitlines()[-1], p.stdout


def test_doctor_ok_when_engine_importable(env):
    rc, last, out = _doctor(dict(env, NUTCRACKER_PYTHON=sys.executable))
    assert rc == 0 and last.startswith("Nutcracker doctor: OK"), out
    assert "nutcracker-ai" in out or "source checkout" in out


def test_doctor_names_fix_when_engine_missing(env, tmp_path):
    e = dict(_broken_engine_env(env, tmp_path), NUTCRACKER_PYTHON=sys.executable)
    e.pop("NUTCRACKER_DISABLE", None)
    # -I in the engine check ignores PYTHONPATH, so point the launcher at a Python that has no engine at all.
    bare = tmp_path / "bare"
    import venv as _venv

    _venv.EnvBuilder(with_pip=False).create(bare)
    e["NUTCRACKER_PYTHON"] = str(bare / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    rc, last, out = _doctor(e)
    assert rc == 1 and "PROBLEM" in last and "/nutcracker:setup" in last, out


# --- savings report ---------------------------------------------------------------------------------------------

SAVINGS = ROOT / "scripts" / "nc_savings.py"


def _savings(env, *args):
    p = subprocess.run([sys.executable, str(SAVINGS), *args], capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout


def test_savings_report_counts_shortened_output_and_restores(env, tmp_path):
    out = run_hook(env, bash_payload(big_log()))
    ref = out["hookSpecificOutput"]["updatedToolOutput"].split("stored as ")[1].split(".")[0]
    s = json.loads(_savings(env, "--json").split("\nReport: ")[0])
    assert s["outputs_shortened"] == 1 and s["estimated_net_tokens_removed"] > 10_000 and s["reopen_pct"] == 0.0
    assert float(s["estimated_input_value_usd"]) > 0
    before = s["estimated_net_tokens_removed"]

    mcp_session(env, [INIT, call(2, "grep_context", ref=ref, pattern="ERROR")])
    s = json.loads(_savings(env, "--json").split("\nReport: ")[0])
    assert s["restore_calls"] == 1 and s["reopen_pct"] == 100.0 and 0 < s["estimated_net_tokens_removed"] < before

    text = _savings(env, "--input-rate", "4", "--html")
    assert text.startswith("Nutcracker savings estimate") and "$4 per 1,000,000 tokens" in text
    report = (tmp_path / "savings-report.html").read_text(encoding="utf-8")
    assert "<title>Nutcracker savings</title>" in report and "Quality" in report and "Bash" in report
    # the ledger holds sizes only, never the output itself
    assert "frobnicate" not in (tmp_path / "savings.jsonl").read_text(encoding="utf-8")


def test_savings_report_with_nothing_yet(env, tmp_path):
    text = _savings(env, "--html")
    assert "No output reductions recorded" in text and (tmp_path / "savings-report.html").exists()


# --- cross-platform launch ----------------------------------------------------------------------------------------

def test_mcp_config_does_not_need_sh():
    for cfg in (ROOT / ".mcp.json", ROOT / "extras" / "variant_with_agent" / ".mcp.json"):
        server = json.loads(cfg.read_text())["mcpServers"]["nutcracker"]
        assert server["command"] == "${NUTCRACKER_PYTHON:-python3}"
        assert server["args"] == ["${CLAUDE_PLUGIN_ROOT}/scripts/nc_mcp.py"]


def test_mcp_relaunches_into_engine_python(env, tmp_path):
    import venv as _venv

    bare = tmp_path / "bare"
    _venv.EnvBuilder(with_pip=False).create(bare)
    bare_py = bare / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run_hook(env, bash_payload(big_log()))
    lines = "\n".join(json.dumps(r) for r in [INIT, call(2, "search_context", query="frobnicate")]) + "\n"
    e = dict(env, NUTCRACKER_PYTHON=sys.executable)
    p = subprocess.run([str(bare_py), "-I", str(MCP)], input=lines, capture_output=True, text=True, env=e, timeout=60)
    replies = [json.loads(l) for l in p.stdout.splitlines()]
    assert replies[0]["result"]["serverInfo"]["name"] == "nutcracker", p.stderr
    assert "frobnicate" in replies[1]["result"]["content"][0]["text"]


def test_hook_handles_non_ascii_output(env):
    text = big_log().replace("compiling", "מקמפל ✓ compiling")
    out = run_hook(env, bash_payload(text))
    assert "מקמפל" in out["hookSpecificOutput"]["updatedToolOutput"]


def test_mcp_relaunches_when_system_engine_is_too_old(env, tmp_path):
    import venv as _venv

    bare = tmp_path / "bare"
    _venv.EnvBuilder(with_pip=False).create(bare)
    bare_py = bare / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    old = tmp_path / "old_engine" / "nutcracker_ai"
    old.mkdir(parents=True)
    (old / "__init__.py").write_text("")  # an old engine without the `outputs` runtime
    run_hook(env, bash_payload(big_log()))
    lines = "\n".join(json.dumps(r) for r in [INIT, call(2, "search_context", query="frobnicate")]) + "\n"
    e = dict(env, NUTCRACKER_PYTHON=sys.executable, PYTHONPATH=str(old.parent))
    p = subprocess.run([str(bare_py), str(MCP)], input=lines, capture_output=True, text=True, encoding="utf-8", env=e, timeout=60)
    replies = [json.loads(l) for l in p.stdout.splitlines()]
    assert "frobnicate" in replies[1]["result"]["content"][0]["text"], p.stdout + p.stderr
