#!/usr/bin/env bash
# Write the plugin archive used by the local build and the release workflow.
set -euo pipefail

if [ "$#" -ne 1 ] || [[ "$1" != *.zip ]]; then
  echo "usage: bash tools/package_plugin.sh OUTPUT.zip" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
STAGING="$(mktemp -d "$(dirname "$OUT")/.nutcracker-package.XXXXXXXX")"
trap 'rm -rf "$STAGING"' EXIT

(cd "$ROOT" && zip -qr "$STAGING/plugin.zip" nutcracker-claude-code \
  -x '*/.venv/*' '*/.venv/' '*/__pycache__/*' '*/__pycache__/' '*/.pytest_cache/*' '*/.pytest_cache/')
mv -f "$STAGING/plugin.zip" "$OUT"
