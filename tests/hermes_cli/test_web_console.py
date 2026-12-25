"""The server-rendered console that replaces the dashboard bundle on hosts that cannot build it."""

from __future__ import annotations

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from hermes_cli import web_console


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("HERMES_PYTHON_CONSOLE", "1")
    app = Starlette()
    web_console.mount(app)
    return TestClient(app)


def test_page_attaches_to_the_real_pty_endpoint(client: TestClient) -> None:
    response = client.get("/console")

    assert response.status_code == 200
    body = response.text
    # The console is a xterm.js client for the same socket the SPA uses: no second
    # terminal implementation, no second chat path.
    assert "/api/pty" in body
    assert "/console/assets/xterm.js" in body
    assert "String.fromCharCode(27) + '[RESIZE:'" in body
    assert response.headers["cache-control"] == "no-store"
    # The token comes from the launch link, never from the HTML (dashboard policy).
    assert "__HERMES_SESSION_TOKEN__=" not in body


def test_page_bakes_in_a_proxy_prefix() -> None:
    html = web_console.page_html("/hermes")

    assert '"/hermes/console/assets/xterm.js"' in html
    assert "https://" not in html  # ws/wss chosen from location at runtime


def test_vendored_assets_are_served(client: TestClient) -> None:
    script = client.get("/console/assets/xterm.js")
    styles = client.get("/console/assets/xterm.css")

    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert len(script.content) > 100_000  # the real bundle, not a stub
    assert styles.status_code == 200
    assert "text/css" in styles.headers["content-type"]


def test_unknown_asset_is_a_404(client: TestClient) -> None:
    assert client.get("/console/assets/../../etc/passwd").status_code == 404
    assert client.get("/console/assets/nope.js").status_code == 404


def test_env_switch_disables_the_console(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HERMES_PYTHON_CONSOLE", "0")
    app = Starlette()
    web_console.mount(app)

    assert TestClient(app).get("/console").status_code == 404
