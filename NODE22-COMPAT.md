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

## Still unsupported on this host

- `apps/desktop`: Electron requires macOS 11+; no version of Electron runs on
  Catalina. Out of scope permanently on this machine.
- `web/` (dashboard): pinned to Vite 8 + Tailwind 4 + `@rolldown/plugin-babel`;
  Vite 8 needs `rolldown`/`lightningcss` native binaries. Needs the same treatment
  as `ui-tui` (Vite 6, drop the rolldown babel plugin) before it can install here.
- `apps/docs`: own npm lockfile (excluded from the pnpm workspace) and its scripts
  use `import.meta.main`, which is Node 24+. Docs are not needed to run Hermes.
- `tests-js/`: still pinned to Vite 8 / Vitest 4; downgrade pending.

## Branch convention

Fork: `janipasanen/hermes-agent`. Branches: `jani/dev` (0.13.0 reference + goal-judge
fix), `jani/node22` (this branch). If a dependency ever needs a source patch rather
than a version pin, fork it as `janipasanen/<package>` with a `jani/node22` branch and
point a pnpm override at the git URL. No library fork is needed today: every package
in the TUI dependency tree either accepts Node 22 already or has a version that does.
