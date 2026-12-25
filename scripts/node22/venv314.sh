#!/usr/bin/env bash
# Build a Python 3.14 environment for a Hermes checkout, so the dependency set that
# pyproject gates behind `python_version >= '3.14'` actually installs.
#
# Why this exists: Hermes 1.0.6 gates browser-harness, websockets, fastapi, pathspec and
# quickjs-ng behind `python_version >= '3.14'`. An environment built on 3.11 silently skips
# them, and the visible cost is large: the whole browser toolset reports "system dependency
# not met", the dashboard will not boot, and every start prints "the dependency environment
# is built for Python 3.14, but this process runs Python 3.11".
#
# CPython 3.14.5 does run on macOS 10.15: uv's macos-x86_64 standalone build reports
# OpenSSL 3.5.6 and imports ssl/sqlite3 without patching. So the fix is an interpreter, not a
# port of the dependency set.
#
# This script never touches an existing environment: it creates `<checkout>/.venv314`.
#
# Usage:
#   scripts/node22/venv314.sh [checkout]     # default: the repository this script lives in
#   <checkout>/.venv314/bin/hermes --version
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKOUT="${1:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
VENV="$CHECKOUT/.venv314"
PY_MINOR="3.14"

say() { printf '  %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[ -f "$CHECKOUT/pyproject.toml" ] || die "no pyproject.toml in $CHECKOUT"
if [ -n "${UV:-}" ]; then
  UV_BIN="$UV"
elif command -v uv >/dev/null 2>&1; then
  UV_BIN="$(command -v uv)"
elif [ -x "$HOME/.local/bin/uv" ]; then
  UV_BIN="$HOME/.local/bin/uv"
else
  die "uv not found: install it (https://docs.astral.sh/uv/) or set UV=/path/to/uv"
fi

echo "== interpreter"
if ! "$UV_BIN" python find "$PY_MINOR" >/dev/null 2>&1; then
  say "installing CPython $PY_MINOR (standalone build; no admin rights needed)"
  "$UV_BIN" python install "$PY_MINOR"
fi
PY="$("$UV_BIN" python find "$PY_MINOR")"
say "$("$PY" -c 'import sys, ssl, platform; print(f"python {sys.version.split()[0]} | ssl {ssl.OPENSSL_VERSION.split()[1]} | macOS {platform.mac_ver()[0]}")')"

echo "== environment"
if [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" 2>/dev/null; then
  say "reusing $VENV"
else
  rm -rf "$VENV"
  "$UV_BIN" venv --python "$PY_MINOR" "$VENV" >/dev/null
  say "created $VENV"
fi

echo "== the checkout and its dependencies (this pulls in the 3.14-gated core set)"
"$UV_BIN" pip install --python "$VENV/bin/python" -e "$CHECKOUT" --no-progress

echo "== verify"
"$VENV/bin/python" - <<'PY'
import browser_harness        # the browser toolset's engine
import browser_harness.run    # noqa: F401 - the entry point tools/browser_use_cli.py runs
import fastapi                # the dashboard and web console
import pathspec               # desktop build stamps
import websockets             # the CDP supervisor
import sys

print(f"  python          {sys.version.split()[0]}")
print(f"  browser_harness {browser_harness.__file__}")
print(f"  fastapi         {fastapi.__version__}")
print(f"  websockets      {websockets.__version__}")
PY
"$VENV/bin/python" -m hermes_cli.main --version >/dev/null
echo "  hermes_cli      starts"

cat <<EOF

Done. Use it directly:
  $VENV/bin/hermes --version
  $VENV/bin/python -m hermes_cli.main doctor

The live install (~/.hermes/hermes-agent) is untouched: it is its own checkout and venv.
EOF
