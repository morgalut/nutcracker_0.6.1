#!/bin/sh
# Run a plugin script with the Python that has the Nutcracker engine:
#   1. $NUTCRACKER_PYTHON, if set
#   2. the venv made by /nutcracker:setup  (${NUTCRACKER_HOME:-~/.nutcracker}/venv)
#   3. python3 (or python)
# Usage: run.sh <script.py> [args...]   (stdin is passed through: hooks read their payload from it)
here=$(dirname "$0")
script="$here/$1"
shift
venv="${NUTCRACKER_HOME:-$HOME/.nutcracker}/venv"
if [ -n "$NUTCRACKER_PYTHON" ]; then
  py="$NUTCRACKER_PYTHON"
elif [ -x "$venv/bin/python" ]; then
  py="$venv/bin/python"
elif [ -x "$venv/Scripts/python.exe" ]; then
  py="$venv/Scripts/python.exe"
else
  # Before setup: first interpreter that really runs (Windows ships python3/python stubs that only open the Store).
  py=
  for cand in python3 python py; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1; then py=$cand; break; fi
  done
  [ -n "$py" ] || exit 0   # no Python at all: do nothing rather than fail every tool call
fi
exec "$py" "$script" "$@"
