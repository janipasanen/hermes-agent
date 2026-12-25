# node22 branch — Node 22 / macOS 10.15 compatibility

This branch (`jani/node22`) is a personal fork branch of `NousResearch/hermes-agent`
main (v1.0.6). Upstream requires Node >= 26. Node 26's `darwin-x64` binary is linked
against macOS 13.5 system libraries and cannot load on this machine, so this branch
re-bases the JavaScript toolchain on Node 22 and on dependency versions whose native
binaries still link against macOS 10.15-era frameworks.

Target host: macOS 10.15.8 (Catalina), Intel x86_64, Node v22.22.0, pnpm 12.15.0,
Python 3.14.5. Disk/worktree: `~/Developer/hermes-node22`.

## What actually failed, and why

Everything below was measured by executing the binary on this host, not inferred.

| Binary | Upstream pin | Verdict on macOS 10.15 |
|---|---|---|
| Node | 26.15.1 | **Fails to load**: `dyld: Symbol not found: __ZNKSt3__115basic_stringbuf…`, built for macOS 13.5 |
| Node | 22.22.0 | Works: OpenSSL 3.5.4, 146 TLS roots via Security.framework, HTTPS fetch 200 |
| esbuild | 0.28.2 | **Fails**: `Symbol not found: _SecTrustCopyCertificateChain`, built for macOS 12+ |
| esbuild | 0.25.12 | Works (0.19.12–0.25.12 all verified) |
| lefthook | 2.2.4 | **Fails**: built for macOS 13.0 |
| lefthook | 1.13.0 | Works (1.13.2+ all rebuilt against macOS 12+) |
| oxlint | 1.96.0 | Works |
| oxfmt | 0.79.0 | Works |

`_SecTrustCopyCertificateChain` is a Security.framework symbol introduced after
macOS 10.15; Go/Rust binaries built with a newer SDK weak-link it and die at load.
The Node runtime itself is fine — the failures came from toolchain *binaries*.

## Changes on this branch

1. `package.json`, `apps/desktop/package.json`: `engines.node` `>=26` → `>=22`.
2. `pm/lock.json`: Node pin `26.15.1` → `22.22.0` with the official SHA-256 for every
   artifact (darwin-arm64/x64, linux-arm64/x64, linux-arm64-musl, linux-x64-musl,
   win32-arm64/x64). pnpm pin stays at 12.15.0 — it runs on Node 22.
3. `pnpm-workspace.yaml`: `overrides.esbuild: 0.25.12`; `allowBuilds` re-keyed to
   `esbuild@0.25.12` and `lefthook@1.13.0`.
4. `ui-tui/package.json`, `ui-tui/packages/hermes-ink/package.json`:
   esbuild `0.28.2` → `0.25.12`, tsx `4.23.15` → `4.20.3` (tsx 4.21+ hard-depends on
   esbuild ~0.27/0.28), vitest `4.1.12` → `3.2.7`, explicit `vite 6.3.7`.
   Vitest 4 pulls Vite 8, which depends on `rolldown` + `lightningcss` native
   binaries; Vite 6 keeps the pure-JS rollup path and esbuild ^0.25.
5. `tests-js/node-engine-alignment.test.ts`: policy matrix now accepts 22.x/24/26/27
   and rejects <22, matching the new engines range.
6. Root `lefthook` `2.2.4` → `1.13.0`.

## Verified on this host

```
node --version                      v22.22.0
pnpm install --filter hermes-tui…    OK (esbuild 0.25.12 postinstall, lefthook 1.13.0 postinstall)
pnpm --dir ui-tui run build          OK — dist/entry.js 4.1 MB in 418 ms
node ui-tui/dist/entry.js --version  runs (prints "hermes-tui: no TTY" as expected)
pnpm --dir ui-tui run test           272/282 files, 2207/2251 tests pass
```

`lefthook` reports "Git version is too old. Minimum supported version is 2.31.0"
(this host has Git 2.24.3). Hook installation is skipped; that is cosmetic, hooks do
not affect the app.

## Remaining red tests (13 tests / 9 files) — classified

- `src/__tests__/syntax.test.ts` (3): pre-existing upstream regression, unrelated to
  this branch. Commit `3ba6eebc7cb` ("feat(themes): dedicated code-syntax palette
  keys") changed `highlightLine` to return `t.color.syntaxComment` but did not update
  the test, which still expects `t.color.muted`.
- `pendingInputLock.test.ts`, `execFileNoThrow.test.ts`: wall-clock bound assertions
  (254 ms vs <250 ms, 1044 ms vs <500 ms) failing on this slow 2013-era CPU.
- `cursorDriftRegression`, `coldPendingRenderer`, `canonicalUsageTotals`,
  `canonicalSlashCommands`, `submissionDestinationRenderer`,
  `createGatewayEventHandler` (palette polarity): not yet classified — likely
  fake-timer/ordering differences between vitest 3 and 4, needs a per-test look.
  These must be triaged before calling the branch green.

## Native paths for the two blocked surfaces (no Electron, no JS build)

Both surfaces exist here — written for this host instead of blocked:

**`hermes desktop` / `hermes gui`** — Electron 23+ requires macOS 11, so
`hermes_cli/desktop_terminal.py` takes over: it detects the unsupported OS, refuses to
build an Electron renderer nothing can display, and opens the TUI in the operator's
terminal emulator (iTerm2 if installed, else Terminal.app) via AppleScript, pinned to the
same profile and working directory. `HERMES_DESKTOP_FORCE_ELECTRON=1` restores the old
path; `HERMES_DESKTOP_DRY_RUN=1` prints the command instead of opening a window.
Verified on this host: a real Terminal window opened and the TUI came up.

**`hermes dashboard`** — the React SPA cannot be built here (Vite 8 + Tailwind 4 native
engine), so `hermes_cli/web_console.py` serves a server-rendered replacement when
`web_dist` is missing: one page plus a vendored xterm.js (MIT, `web_console_assets/`)
attached to the same `/api/pty` WebSocket the SPA uses. The TUI is still the app — the
browser is only a terminal, and the token still comes from the launch link, never from
the HTML. Disable with `web.python_console: false` or `HERMES_PYTHON_CONSOLE=0`.

This host's Python install ships starlette without fastapi, so the console mounts through
`router.add_route` rather than FastAPI's `@app.get` shortcut.

Tests: `tests/hermes_cli/test_desktop_terminal.py` (10) and
`tests/hermes_cli/test_web_console.py` (5), run against the installed venv with
`PYTHONPATH` pointed at this checkout.

## Verified on this host (2026-12-25)

Everything below was executed on this machine, not inferred:

| Surface | Result |
|---|---|
| `pnpm install --filter hermes-tui...` | OK (esbuild 0.25.12, lefthook 1.13.0 postinstalls run) |
| `pnpm --dir ui-tui run build` | OK — dist/entry.js 4.1 MB in 418 ms |
| `pnpm --dir ui-tui run test` | 272/282 files, 2207/2251 tests pass |
| `web/` build (Vite 8 + Tailwind 4) | **works** — `vite build` produced hermes_cli/web_dist; the SPA serves and its CHAT tab runs the TUI in a browser terminal |
| `hermes desktop` | opens a Terminal window running the TUI (Electron skipped) |
| `hermes desktop --install-app` | compiles `~/Applications/Hermes.app` — double-click opens the TUI; verified end to end (the applet's python3 renders the TUI in Terminal) |
| live install `hermes --tui` | works after `scripts/node22/fix-live-tui-esbuild.sh` (esbuild 0.25.12 override + `npm run build`) |

Two corrections to the first pass of this document, both measured after it was written:

- **The dashboard SPA is not blocked.** Vite 8, Tailwind 4 and its native engine do run
  here; the earlier "cannot build the SPA" note was wrong. `hermes dashboard` builds
  `web_dist` and serves the real UI. The Python console (`web_console.py`) remains as a
  fallback for hosts with no bundle, not as the main path.
- **The live install needed two packages**: `fastapi` and `ptyprocess` were missing from
  `~/.hermes/hermes-agent/venv`, which is why the dashboard refused to boot and its chat
  pane said "Chat could not start: The `ptyprocess` package is missing". Both are now
  installed there (`uv pip install fastapi ptyprocess`).

### The one binary wall that is real

`esbuild >= 0.26` ships a darwin binary built for macOS 12 and dies on 10.15 with
`Symbol not found: _SecTrustCopyCertificateChain`. That single pin explains every failure
seen in this session: the pnpm workspace (fixed with a pnpm override), the live install's
`npm install` (fixed by `scripts/node22/fix-live-tui-esbuild.sh`), and anything else that
pulls `tsx` transitively. `lefthook >= 1.13.4` has the same problem; `1.13.0` runs.

## The Python interpreter is the other half of the problem

Two Hermes generations are on this machine, and they are not the same program:

| Checkout | Version | Venv |
|---|---|---|
| `~/.hermes/hermes-agent` (the live install that serves this shell) | **0.13.0** | Python 3.11.10, 88 packages |
| `~/Developer/hermes-node22` (this branch, upstream main) | **1.0.6** | built by `scripts/node22/venv314.sh` → `.venv314`, Python 3.14.5 |

In 1.0.6, `pyproject.toml` gates a large part of the *core* dependency set behind
`python_version >= '3.14'` — `browser-harness`, `websockets`, `fastapi`, `pathspec` and
`quickjs-ng` among them. An environment built on Python 3.11 skips every one of them, and
that is exactly what an 11-era venv does. The visible cost:

| Symptom | Cause |
|---|---|
| `browser`, `browser-cdp`, `browser-use` toolsets ⚠ "system dependency not met" | `browser_harness` never installed (3.14-gated) |
| dashboard refused to boot; chat said "`ptyprocess` is missing" | `fastapi` not installed (3.14-gated), `ptyprocess` missing |
| `pathspec`, `quickjs` absent | same gate |

Python 3.14 *does* run on Catalina, so the fix is an interpreter rather than a port:

```
uv python install 3.14      -> CPython 3.14.5 (macos-x86_64-none), 24.7 MiB, 5.4 s
python3.14 -c 'import ssl'  -> 3.14.5 | ssl 3.5.6 | macOS 10.15.8
```

```bash
scripts/node22/venv314.sh                 # builds <checkout>/.venv314 and verifies the gated imports
.venv314/bin/hermes --version
```

It never touches the live install. **Rebuilding 0.13.0's venv on 3.14 does not help**: that
generation has no `browser-harness` dependency at all (no `hermes_cli/browser_runtime.py`
either — the browser stack was rewritten for 1.0.x), so the work belongs to this branch, not
to the live tree. That experiment was run and rolled back; the 3.11 venv is intact.

`chromium_missing_hint()`'s older advice — `hermes pm install chromium` — cannot work here
either: that package is Chrome for Testing, whose macOS floor is 11. See below.


## Browser automation on this host

Chrome for Testing (the build `pm install chromium` stages, and the one the Docker image
bakes — currently Chrome 149) is built for macOS 11+: on 10.15 it dies in dyld with
`Library not loaded: /System/Library/Frameworks/AVFAudio.framework` before CDP ever
listens. The Playwright cache on this machine (`chromium-1228`) has the same defect.

What does run is the host's own **Google Chrome 128.0.6613.138** — the last milestone that
supports Catalina. `hermes_cli/browser_runtime.py` therefore, on a macOS below 11 only:

1. probes a staged binary with `--version` (result cached per path + mtime) and keeps it if
   it actually launches;
2. otherwise falls back to an installed browser application — `/Applications/Google Chrome.app`,
   then Chromium, Edge, Brave, Vivaldi, in that order, resolved through each bundle's
   `CFBundleExecutable`;
3. and `chromium_missing_hint()` names the macOS floor instead of suggesting a package
   that cannot work.

Every other host keeps the resolution order unchanged.

Verified end to end on 10.15.8 with a Python 3.14 venv:

- `chromium_executable()` → `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`
- `launch_chromium()` + CDP: navigated a `data:` page, read back title, DOM text and UA
  (`HeadlessChrome/128.0.0.0`)
- the real tool: `browser_exec(...)` → `exit_code 0`, `HEADING: Catalina`,
  `UA: … HeadlessChrome/128.0.0.0 …`
- `hermes doctor`: `✓ Chromium (/Applications/Google Chrome.app/Contents/MacOS/Google Chrome)`

Tests: `tests/hermes_cli/test_browser_runtime.py` — 16 passed, 1 skipped (the Windows case).

## Still unsupported on this host

- `apps/desktop`: Electron requires macOS 11+. Not a gap any more: `hermes desktop`
  routes to the TUI launcher above, and `hermes desktop --install-app` gives a
  double-clickable `Hermes.app` that does the same. The Electron app itself stays
  unbuildable here — and is not needed.
- `apps/docs`: own npm lockfile (excluded from the pnpm workspace) and its scripts
  use `import.meta.main`, which is Node 24+. Docs are not needed to run Hermes.
- `tests-js/`: still pinned to Vite 8 / Vitest 4. The `web/` SPA disproved the assumption
  that Vite 8 is blocked here, so this pin is probably unnecessary — the suite still owes
  a run on this host.
- `quickjs-ng` (computer_use's JS plans) publishes no darwin-x64 wheel; the gate also
  requires `platform_machine == arm64` on macOS, so `computer_use` stays off on this Intel
  host by upstream design.

## The desktop surface without Electron

`hermes desktop` never reaches Electron on this host, so the surface is the TUI in a real
window. Three details that were measured, not assumed:

- **Appearance is config, not constants.** `desktop.terminal.profile` (default `Pro`, the
  dark Terminal profile) and `desktop.terminal.bounds: [l, t, r, b]` (default
  `[100, 80, 1120, 800]`) drive the window; a profile Terminal does not have is skipped
  rather than failing the launch. Font size is **not** scriptable — Terminal reports
  `size` read-only on both a window and a settings set — so the geometry carries the look.
- **`do script` needs no `sh -c` wrapper** — a wrapper broke on the title `printf`'s own
  quotes (`zsh: no such file or directory: Hermes`).
- **An applet launched by Finder cannot use `do script`.** It has no Automation grant for
  Terminal, so the call fails silently and no window appears. The bundle therefore carries
  `Contents/Resources/hermes-launch.command` and the applet runs
  `do shell script "open -a Terminal " & quoted form of …`, which needs no permission.
  Verified by double-clicking the built bundle: Terminal opened and its `processes`
  listed `python3` running the TUI.


## Branch convention

Fork: `janipasanen/hermes-agent`. Branches: `jani/dev` (0.13.0 reference + goal-judge
fix), `jani/node22` (this branch). If a dependency ever needs a source patch rather
than a version pin, fork it as `janipasanen/<package>` with a `jani/node22` branch and
point a pnpm override at the git URL. No library fork is needed today: every package
in the TUI dependency tree either accepts Node 22 already or has a version that does.
