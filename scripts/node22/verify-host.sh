#!/usr/bin/env bash
# Reproduce this host's adapted Hermes end to end. Third party, no context needed:
#
#   bash scripts/node22/verify-host.sh
#
# Exit 0 only when every check passes; each step prints its own PASS/FAIL line.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1
VENV="$ROOT/.venv314"
PY="$VENV/bin/python"
FAILED=0

step() { printf '\n=== %s\n' "$1"; }
ok()   { printf 'PASS  %s\n' "$1"; }
bad()  { printf 'FAIL  %s\n' "$1"; FAILED=$((FAILED + 1)); }

step "host"
printf 'macOS   %s (%s)\n' "$(sw_vers -productVersion 2>/dev/null)" "$(uname -m)"
printf 'CPU     %s\n' "$(sysctl -n machdep.cpu.brand_string 2>/dev/null)"
printf 'RAM     %s GB\n' "$(( $(sysctl -n hw.memsize 2>/dev/null) / 1073741824 ))"
printf 'node    %s\n' "$(node --version 2>/dev/null || echo missing)"
printf 'python  %s\n' "$("$PY" --version 2>&1 || echo 'missing .venv314')"
[ -x "$PY" ] && ok "Python 3.14 environment present (.venv314)" \
             || bad "no .venv314 — run: bash scripts/node22/venv314.sh"

if [ ! -x "$PY" ]; then
  step "verdict"
  echo "INCOMPLETE — build the environment first: bash scripts/node22/venv314.sh"
  exit 1
fi

step "the dependency set pyproject gates behind python_version >= 3.14"
"$PY" - <<'PYCODE' && ok "browser-harness, fastapi, websockets, pathspec import" || bad "a gated core dependency is missing"
import browser_harness, browser_harness.run, fastapi, pathspec, websockets
print("browser_harness", browser_harness.__file__)
print("websockets", websockets.__version__, "fastapi", fastapi.__version__)
PYCODE

step "browser resolution on this host"
"$PY" - <<'PYCODE' && ok "chromium_executable() resolves a launchable browser" || bad "no launchable browser resolved"
import sys
from hermes_cli.browser_runtime import chromium_executable, chromium_missing_hint
path = chromium_executable()
print("resolved:", path)
if not path:
    print("hint:", chromium_missing_hint())
    sys.exit(1)
PYCODE

step "a real page driven over CDP (launches the host browser)"
"$PY" scripts/node22/verify_browser_cdp.py && ok "CDP navigation + DOM read" || bad "CDP navigation failed"

step "the browser toolset the agent calls (browser_exec)"
HERMES_HOME="${HERMES_HOME:-$ROOT/.hermes-verify}" "$PY" - <<'PYCODE' && ok "browser_exec drove a page and read the DOM" || bad "browser_exec failed"
import json, sys
from tools.browser_use_cli import browser_exec, browser_exec_available
if not browser_exec_available():
    print("browser_exec unavailable — the harness did not import")
    sys.exit(1)
# page_info() + js() are browser-harness helpers; there is no get_text() (that was my first
# mistake here, and the harness reported it honestly with exit_code 1 and a traceback).
script = (
    "new_tab('data:text/html,<title>verify</title><h1 id=h>ok</h1>')\n"
    "print('TITLE', page_info()['title'])\n"
    "print('DOM', js(\"document.querySelector('#h').textContent\"))\n"
)
raw = browser_exec(script)
result = json.loads(raw) if isinstance(raw, str) else raw
print("success:", result.get("success"), "exit_code:", result.get("exit_code"))
print((result.get("output") or "").strip()[:300])
if (result.get("stderr") or "").strip():
    print("stderr:", result["stderr"].strip()[:300])
sys.exit(0 if result.get("success") and "verify" in (result.get("output") or "") else 1)
PYCODE

step "the desktop surface (dry run: nothing is launched or written)"
"$PY" -m hermes_cli.main desktop --print-command 2>&1 | tail -12
"$PY" -m hermes_cli.main desktop --print-command >/dev/null 2>&1 \
  && ok "hermes desktop falls back to the terminal launcher" \
  || bad "hermes desktop did not produce a launch plan"

step "unit tests for the adapted pieces"
HERMES_PYTHON="$PY" bash scripts/run_tests.sh -q tests/hermes_cli/test_browser_runtime.py tests/hermes_cli/test_desktop_terminal.py \
  && ok "browser + desktop suites" || bad "test suite failed"

step "verdict"
if [ "$FAILED" -eq 0 ]; then
  echo "PASS — this host runs the adapted functionality end to end"
  exit 0
fi
echo "FAIL — $FAILED check(s) failed above"
exit 1
