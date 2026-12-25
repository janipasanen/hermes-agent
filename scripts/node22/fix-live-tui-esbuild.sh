#!/usr/bin/env bash
# Make the *live* install's TUI build on macOS 10.15 (Catalina).
#
# Why: the installed tree is a separate npm project (~/.hermes/hermes-agent/ui-tui) with
# its own lockfile. It resolves esbuild 0.27.x transitively (via tsx), and every esbuild
# >= 0.26 ships a darwin binary linked against macOS 12+ Security.framework, so
# `npm install` dies with:
#   dyld: Symbol not found: _SecTrustCopyCertificateChain
#   ... bin/esbuild (which was built for Mac OS X 12.0)
# and `hermes --tui` reports "Installing TUI dependencies… npm install failed."
#
# What this does: pins esbuild 0.25.12 (verified to run on 10.15) through npm overrides in
# that tree, reinstalls, and rebuilds the TUI. Idempotent.
#
# Usage: scripts/node22/fix-live-tui-esbuild.sh [HERMES_CHECKOUT]
set -euo pipefail

CHECKOUT="${1:-$HOME/.hermes/hermes-agent}"
TUI="$CHECKOUT/ui-tui"
PIN="0.25.12"

[ -d "$TUI" ] || { echo "no TUI at $TUI" >&2; exit 1; }

python3 - "$TUI/package.json" "$PIN" <<'PY'
import json, sys
path, pin = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as fh:
    data = json.load(fh)
overrides = data.setdefault("overrides", {})
if overrides.get("esbuild") == pin:
    print(f"already pinned: esbuild {pin}")
else:
    overrides["esbuild"] = pin
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    print(f"pinned esbuild {pin} in {path}")
PY

cd "$TUI"
npm install --no-audit --no-fund
npm run build
echo "TUI built: $TUI/dist/entry.js — 'hermes --tui' now starts on this host."
