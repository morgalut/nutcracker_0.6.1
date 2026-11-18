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
  py=$(command -v python3 || command -v python)
fi
exec "$py" "$script" "$@"
