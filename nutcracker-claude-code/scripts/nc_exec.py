#!/usr/bin/env python3
"""Run an explicit argv through Nutcracker, preserving the command's exit status.

Used by the Codex skill through its normal shell tool and approval flow.
"""
from __future__ import annotations

import hashlib
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import nc_hook


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.home:
        os.environ["NUTCRACKER_HOME"] = args.home
    command = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        print("usage: nc_exec.py -- COMMAND [ARG ...]", file=sys.stderr)
        return 2
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = result.stdout.decode("utf-8", errors="replace")
    workspace = os.path.normcase(str(Path.cwd().resolve()))
    session = "codex-" + hashlib.sha256(workspace.encode()).hexdigest()[:32]
    try:
        replacement = nc_hook.shrink(session, "Bash", text, uuid.uuid4().hex,
                                     json.dumps({"argv": command}), json.dumps(command))
    except Exception:
        replacement = None
    if replacement is None:
        # Preserve original bytes when the engine is unavailable or output is small.
        sys.stdout.buffer.write(result.stdout)
    else:
        print(replacement)
    return result.returncode if result.returncode >= 0 else 128 - result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
