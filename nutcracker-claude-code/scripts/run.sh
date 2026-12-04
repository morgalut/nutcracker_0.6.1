#!/bin/sh
# Run a plugin script with the Python that has the Nutcracker engine:
#   1. $NUTCRACKER_PYTHON, if set
#   2. the venv made by /nutcracker:setup  (${NUTCRACKER_HOME:-~/.nutcracker}/venv)
#   3. python3 (or python)
# Usage: run.sh <script.py> [args...]   (stdin is passed through: hooks read their payload from it)
here=$(dirname "$0")
export PYTHONUTF8=1
script="$here/$1"
shift
venv="${NUTCRACKER_HOME:-$HOME/.nutcracker}/venv"
# Native Python uses Windows paths; Git Bash needs POSIX paths when launching it.
if command -v cygpath >/dev/null 2>&1; then
  venv=$(cygpath -u "$venv")
fi
if [ -n "$NUTCRACKER_PYTHON" ]; then
  py="$NUTCRACKER_PYTHON"
  if command -v cygpath >/dev/null 2>&1; then
    py=$(cygpath -u "$py")
  fi
elif [ -x "$venv/bin/python" ]; then
  py="$venv/bin/python"
elif [ -x "$venv/Scripts/python.exe" ]; then
  py="$venv/Scripts/python.exe"
else
  # Windows can have a python3 Store alias that exists but cannot run Python.
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; assert sys.version_info >= (3, 10)' >/dev/null 2>&1; then
      exec "$candidate" "$script" "$@"
    fi
  done
  if command -v py >/dev/null 2>&1 && py -3 -c 'import sys; assert sys.version_info >= (3, 10)' >/dev/null 2>&1; then
    exec py -3 "$script" "$@"
  fi
  echo "Nutcracker needs Python 3.10 or newer on PATH. Run /nutcracker:setup after installing Python." >&2
  exit 1
fi
exec "$py" "$script" "$@"
