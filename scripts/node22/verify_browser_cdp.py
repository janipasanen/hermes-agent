"""Prove Hermes drives this host's own browser over CDP — run by scripts/node22/verify-host.sh.

Exit codes: 0 = a real page was navigated and read back; 1 = no browser could be launched;
2 = a browser launched but the page could not be driven. Needs the checkout's .venv314 (it
imports ``websockets`` from there) and a Chrome-family app in /Applications.
"""

import asyncio
import json
import sys
import urllib.request

import websockets

from browser.launcher import launch_chromium, stop_browser
from hermes_cli.browser_runtime import chromium_executable

KEY = "hostverify"


def page_ws(http_url: str) -> str:
    base = http_url.rstrip("/")
    with urllib.request.urlopen(base + "/json/list", timeout=10) as resp:
        targets = json.loads(resp.read())
    pages = [t for t in targets if t.get("type") == "page"]
    if not pages:
        raise SystemExit("no page target: " + json.dumps(targets)[:400])
    return pages[0]["webSocketDebuggerUrl"]


async def drive(cdp_ws: str) -> dict:
    async with websockets.connect(cdp_ws, max_size=20 * 1024 * 1024) as ws:
        state = {"id": 0}

        async def send(method, params=None):
            state["id"] += 1
            mid = state["id"]
            await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if msg.get("id") == mid:
                    return msg

        await send("Page.enable")
        await send("Page.navigate",
                   {"url": "data:text/html,<title>host-native browser works</title>"
                           "<h1 id=x>Catalina</h1>"})
        await asyncio.sleep(0.7)

        async def value(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            if "result" not in r:
                raise SystemExit(f"evaluate failed: {json.dumps(r)[:400]}")
            return r["result"]["result"].get("value")

        return {
            "title": await value("document.title"),
            "heading": await value("document.querySelector('#x').textContent"),
            "ua": await value("navigator.userAgent"),
        }


def main() -> int:
    binary = chromium_executable()
    print("chromium:", binary)
    if not binary:
        print("VERDICT: FAIL — no browser resolved (see hermes doctor)")
        return 1

    browser, err = launch_chromium(KEY, headed=False, ephemeral=True)
    if browser is None:
        print("LAUNCH FAILED:", err)
        print("VERDICT: FAIL — the resolved browser would not start")
        return 1
    print("launched pid:", browser.pid, "cdp:", browser.cdp_url)
    try:
        info = asyncio.run(drive(page_ws(browser.http_url)))
    except (SystemExit, Exception) as exc:  # noqa: BLE001 - any CDP failure is a FAIL, not a traceback
        print("DRIVE FAILED:", exc)
        print("VERDICT: FAIL — launched, but the page could not be driven")
        return 2
    finally:
        stop_browser(KEY)

    print("title:", info["title"])
    print("heading:", info["heading"])
    print("ua:", info["ua"])
    ok = info["title"] == "host-native browser works" and info["heading"] == "Catalina"
    print("VERDICT:", "PASS" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
