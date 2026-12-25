"""Browser console served when the dashboard's JS bundle is unavailable.

``hermes dashboard`` normally serves the Vite build in ``web_dist``. Building that bundle
needs Node >= 26, Vite 8 and Tailwind 4's native (lightningcss) engine, none of which run
on macOS 10.15 — the same reason ``apps/desktop`` (Electron) cannot run here at all.

This module keeps the *function* of the dashboard's chat surface on such hosts without a
JS toolchain: a single server-rendered page plus a vendored xterm.js that attaches to the
existing ``/api/pty`` WebSocket — the same endpoint the SPA uses, which spawns the real
``hermes --tui`` in a PTY. Nothing is re-implemented: the TUI is the app, the browser is
just a terminal.

Enabled by ``web.python_console`` (default true). Set it false to get upstream's
"Frontend not built" 404 back.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from starlette.responses import FileResponse, HTMLResponse, JSONResponse

if TYPE_CHECKING:  # pragma: no cover - typing only
    from fastapi import FastAPI, Request

_ASSETS = Path(__file__).with_name("web_console_assets")
_ASSET_FILES = {"xterm.js": "text/javascript; charset=utf-8", "xterm.css": "text/css; charset=utf-8"}

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Hermes console</title>
<link rel="stylesheet" href="__BASE__/console/assets/xterm.css">
<style>
  html,body{margin:0;height:100%;background:#141414;color:#e8e8e8;
    font:13px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
  #bar{display:flex;align-items:center;gap:12px;padding:6px 12px;background:#1e1e1e;
    border-bottom:1px solid #333;font-size:12px}
  #state{font-weight:600}
  #state.live{color:#00c853}#state.down{color:#ff5252}#state.wait{color:#ffb300}
  #bar a{color:#7fb3ff;text-decoration:none}
  button{background:#2c2c2c;color:#e8e8e8;border:1px solid #444;border-radius:4px;
    padding:3px 10px;font:inherit;cursor:pointer}
  button:hover{background:#383838}
  #wrap{position:absolute;top:30px;left:0;right:0;bottom:0;padding:6px;box-sizing:border-box}
  #term{width:100%;height:100%}
  #msg{padding:24px;max-width:640px;line-height:1.6}
  code{background:#222;padding:1px 5px;border-radius:3px}
</style>
</head>
<body>
<div id="bar">
  <span id="state" class="wait">connecting</span>
  <span id="label">hermes --tui</span>
  <button id="reconnect" title="Start a fresh session">reconnect</button>
  <a href="__BASE__/api/health" target="_blank">health</a>
</div>
<div id="wrap"><div id="term"></div></div>
<script src="__BASE__/console/assets/xterm.js"></script>
<script>
(function () {
  var BASE = __BASE_JS__;
  var params = new URLSearchParams(location.search);
  var token = params.get('token') || window.__HERMES_SESSION_TOKEN__ || '';
  var profile = params.get('profile') || window.__HERMES_INITIAL_PROFILE__ || '';
  var state = document.getElementById('state');
  var label = document.getElementById('label');
  var term = null, ws = null, ro = null;

  function setState(text, cls) { state.textContent = text; state.className = cls; }

  function measure(el, font) {
    var probe = document.createElement('span');
    probe.style.cssText = 'position:absolute;visibility:hidden;white-space:pre;font:' + font;
    probe.textContent = 'M'.repeat(100);
    document.body.appendChild(probe);
    var w = probe.getBoundingClientRect().width / 100;
    document.body.removeChild(probe);
    return w || 8;
  }

  function geometry() {
    var wrap = document.getElementById('wrap');
    var lh = 1.35 * 13;
    var cw = measure(wrap, '13px "JetBrains Mono",Menlo,Monaco,monospace');
    return {
      cols: Math.max(20, Math.floor((wrap.clientWidth - 12) / cw)),
      rows: Math.max(5, Math.floor((wrap.clientHeight - 12) / lh))
    };
  }

  function sendResize() {
    if (!term || !ws || ws.readyState !== 1) return;
    ws.send(String.fromCharCode(27) + '[RESIZE:' + term.cols + ';' + term.rows + ']');
  }

  function connect(fresh) {
    if (ws) { try { ws.close(); } catch (e) {} }
    var q = new URLSearchParams();
    if (token) q.set('token', token);
    if (profile) q.set('profile', profile);
    if (fresh) q.set('fresh', '1');
    var scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(scheme + '//' + location.host + BASE + '/api/pty?' + q.toString());
    ws.binaryType = 'arraybuffer';
    setState('connecting', 'wait');
    ws.onopen = function () { setState('live', 'live'); term.focus(); sendResize(); };
    ws.onmessage = function (ev) {
      if (typeof ev.data === 'string') {
        if (ev.data.charAt(0) === '{') {
          try {
            var msg = JSON.parse(ev.data);
            if (msg && msg.type === 'resume' && msg.id) label.textContent = 'session ' + msg.id;
          } catch (e) {}
          return;
        }
        term.write(ev.data);
        return;
      }
      term.write(new Uint8Array(ev.data));
    };
    ws.onclose = function (ev) {
      setState(ev.code === 1000 ? 'closed' : 'disconnected', 'down');
    };
    ws.onerror = function () { setState('error', 'down'); };
  }

  function boot() {
    if (!window.Terminal) {
      document.getElementById('term').innerHTML =
        '<div id="msg">xterm.js failed to load from <code>' + BASE +
        '/console/assets/xterm.js</code>. Check the server log.</div>';
      return;
    }
    var g = geometry();
    term = new Terminal({
      cols: g.cols, rows: g.rows, cursorBlink: true, fontSize: 13,
      fontFamily: '"JetBrains Mono",Menlo,Monaco,Consolas,monospace',
      allowProposedApi: true, scrollback: 8000,
      theme: { background: '#141414', foreground: '#e8e8e8', cursor: '#e8e8e8' }
    });
    term.open(document.getElementById('term'));
    term.onData(function (d) { if (ws && ws.readyState === 1) ws.send(d); });
    if (window.ResizeObserver) {
      ro = new ResizeObserver(function () {
        var s = geometry();
        if (s.cols !== term.cols || s.rows !== term.rows) { term.resize(s.cols, s.rows); sendResize(); }
      });
      ro.observe(document.getElementById('wrap'));
    }
    document.getElementById('reconnect').onclick = function () {
      term.reset(); connect(true);
    };
    connect(false);
  }

  boot();
})();
</script>
</body>
</html>
"""


def enabled(application: "FastAPI" | None = None) -> bool:
    """True when this host serves the fallback console instead of the SPA bundle."""
    if os.environ.get("HERMES_PYTHON_CONSOLE", "").strip().lower() in {"0", "false", "no", "off"}:
        return False
    if os.environ.get("HERMES_PYTHON_CONSOLE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return True
    try:
        from hermes_cli.config import load_config

        section = (load_config() or {}).get("web")
    except Exception:  # a host without config yet: this branch exists to work, so serve the page
        return True
    if not isinstance(section, dict):
        return True
    value = section.get("python_console")
    return True if value is None else bool(value)


def page_html(base: str) -> str:
    """The console page, with ``base`` (a proxy prefix such as ``/hermes``) baked in."""
    base = base.rstrip("/")
    return (
        _PAGE.replace("__BASE_JS__", json.dumps(base))
        .replace("__BASE__", base)
    )


def _proxy_prefix(raw: str | None) -> str:
    """A safe mount prefix from ``X-Forwarded-Prefix`` (``""`` when absent or unusable).

    Local copy on purpose: the dashboard module that owns the original helper imports
    fastapi at module scope, and this host's install ships starlette without fastapi.
    """
    value = (raw or "").strip()
    if not value.startswith("/"):
        return ""
    segments = [part for part in value.split("/") if part]
    if any(part in {".", ".."} for part in segments):
        return ""
    return "/" + "/".join(segments)


def mount(application: "FastAPI") -> None:
    """Register ``/console`` and its assets. Call before the SPA catch-all route."""
    if not enabled(application):
        return

    async def console_page(request: "Request"):
        prefix = _proxy_prefix(request.headers.get("x-forwarded-prefix"))
        return HTMLResponse(
            page_html(prefix),
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    async def console_asset(request: "Request"):
        name = request.path_params.get("name", "")
        media_type = _ASSET_FILES.get(name)
        path = _ASSETS / name
        if media_type is None or not path.is_file():
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(path, media_type=media_type,
                            headers={"Cache-Control": "public, max-age=86400"})

    # ``add_route`` (not the FastAPI-only ``@app.get`` shortcut) so the same mount works on a
    # plain Starlette app — this host's install ships starlette without fastapi.
    application.router.add_route("/console", console_page, methods=["GET"])
    application.router.add_route("/console/assets/{name}", console_asset, methods=["GET"])