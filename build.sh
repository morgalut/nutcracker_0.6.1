#!/usr/bin/env bash
# Build Nutcracker end to end: compile engine -> test engine -> install -> test plugin -> validate -> zip.
# Stops at the first failure.
#
# Usage:  ./build.sh                 full build
#         ./build.sh --skip-engine   plugin only (use when you changed only the Python plugin scripts)
#         ./build.sh --no-zip        everything except packaging
#
# Settings (environment): NUTCRACKER_VENV (default ~/.nutcracker-venv)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE="$ROOT/nutcracker-engine-src"
PLUGIN="$ROOT/nutcracker-claude-code"
VENV="${NUTCRACKER_VENV:-$HOME/.nutcracker-venv}"
PY="$VENV/bin/python"
WHEEL_NAME="nutcracker_ai-*-cp310-abi3-manylinux_*_x86_64.whl"

SKIP_ENGINE=0; ZIP=1
for arg in "$@"; do
  case "$arg" in
    --skip-engine) SKIP_ENGINE=1 ;;
    --no-zip) ZIP=0 ;;
    -h|--help) sed -n 2,9p "$0"; exit 0 ;;
    *) echo "unknown option: $arg (see --help)"; exit 2 ;;
  esac
done

step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
fail() { printf '\033[31mFAILED: %s\033[0m\n' "$*"; exit 1; }

step "Python environment ($VENV)"
[ -x "$PY" ] || python3 -m venv "$VENV"
"$PY" -m pip -q install --upgrade pytest maturin

if [ "$SKIP_ENGINE" = 0 ]; then
  step "Engine: Rust tests"
  (cd "$ENGINE" && cargo test -q --workspace --exclude context-python) || fail "Rust tests"

  step "Engine: compile release wheel"
  rm -f "$ENGINE"/dist/$WHEEL_NAME
  (cd "$ENGINE" && "$VENV/bin/maturin" build --release --out dist) || fail "maturin build"
  WHEEL="$(ls "$ENGINE"/dist/$WHEEL_NAME | head -1)"

  step "Engine: install wheel"
  "$PY" -m pip -q install --force-reinstall --no-deps "$WHEEL"
  "$PY" -m pip -q install "$WHEEL"   # dependencies, if any are missing

  step "Engine: Python tests"
  (cd "$ENGINE" && "$PY" -m pytest -q python/tests) || fail "engine Python tests"

  # Replace the bundled wheel only when its real contents changed (builds differ in SBOM/RECORD timestamps).
  BUNDLED="$PLUGIN/engine_patch/$(basename "$WHEEL")"
  if [ -f "$BUNDLED" ] && "$PY" - "$BUNDLED" "$WHEEL" <<'PYEOF'
import hashlib, sys, zipfile
def content(p):
    z = zipfile.ZipFile(p)
    return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if "/sboms/" not in n and not n.endswith("/RECORD")}
sys.exit(0 if content(sys.argv[1]) == content(sys.argv[2]) else 1)
PYEOF
  then
    echo "engine_patch/ wheel unchanged (same contents)"
  else
    cp "$WHEEL" "$PLUGIN/engine_patch/"
    echo "copied $(basename "$WHEEL") -> engine_patch/ (contents changed)"
  fi
fi

step "Repo: versions agree, manifests parse, extras copy in sync"
"$PY" "$ROOT/tools/check_release.py" || fail "release checks (fix the listed items)"
"$PY" "$ROOT/tools/evidence.py" --check || fail "evidence index out of date: run python tools/evidence.py"
"$PY" "$ROOT/tools/project_index.py" --check || fail "code index out of date: run python tools/project_index.py"
"$PY" "$ROOT/tools/pnl.py" --check || fail "investor P&L out of date: run python tools/pnl.py"

step "Plugin: tests"
(cd "$PLUGIN" && "$PY" -m pytest -q tests) || fail "plugin tests"

if command -v claude >/dev/null; then
  step "Plugin + marketplace: validate manifests"
  claude plugin validate "$PLUGIN" | tail -1
  claude plugin validate "$ROOT" | tail -1
else
  echo "(claude not found: skipped manifest validation)"
fi

if [ "$ZIP" = 1 ]; then
  VERSION="$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$PLUGIN/.claude-plugin/plugin.json")"
  OUT="$ROOT/nutcracker-claude-code-$VERSION.zip"
  step "Package v$VERSION"
  find "$PLUGIN" \( -name __pycache__ -o -name .pytest_cache \) -prune -exec rm -rf {} +
  [ -e "$OUT" ] && echo "replacing existing $(basename "$OUT") (bump the version in plugin.json to keep it)"
  rm -f "$OUT"
  (cd "$ROOT" && zip -qr "$OUT" "$(basename "$PLUGIN")")
  echo "$OUT ($(du -h "$OUT" | cut -f1))"
fi

step "Done"
