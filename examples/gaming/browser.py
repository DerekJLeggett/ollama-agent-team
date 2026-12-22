"""Check the locally built Gaming route with LAN requests intercepted in Chromium."""
import mimetypes
from pathlib import Path
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def check(browser, frontend, width, height, status, expected):
    dist = frontend / "dist"
    page = browser.new_page(viewport={"width": width, "height": height}, service_workers="block")
    errors = []
    calls = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def serve(route):
        url = urlsplit(route.request.url)
        if url.hostname != "localhost":
            return route.abort()
        path = url.path
        if path == "/gaming":
            html = (dist / "index.html").read_text(encoding="utf8")
            tag = '<script src="/__lan/shim.js"></script>'
            return route.fulfill(content_type="text/html", body=html.replace("<head>", "<head>" + tag))
        if path == "/__lan/shim.js":
            return route.fulfill(path=frontend / "src-tauri/src/lan_shim.js", content_type="application/javascript")
        if path.startswith("/__lan/ipc/"):
            name = path.split("/")[-1]
            calls.append(name)
            if name == "twitch_status":
                if status is None:
                    return route.fulfill(status=500, json={"error": "status unavailable"})
                return route.fulfill(json=status)
            if name == "twitch_top_games":
                return route.fulfill(status=200 if expected else 500, json=[
                    {"id": "1", "name": "Smoke Category", "boxArtUrl": None, "igdbId": None}
                ])
            return route.fulfill(json=[])
        asset = (dist / path.lstrip("/")).resolve()
        if asset.is_relative_to(dist) and asset.is_file():
            mime = "application/javascript" if asset.suffix == ".js" else mimetypes.guess_type(str(asset))[0]
            return route.fulfill(path=asset, content_type=mime or "application/octet-stream")
        return route.fulfill(status=404, body="")

    page.route("**/*", serve)
    page.goto("http://localhost/gaming", wait_until="domcontentloaded")
    page.get_by_text("Gaming", exact=True).first.wait_for(state="attached", timeout=10000)
    if expected:
        page.get_by_text("Smoke Category", exact=True).first.wait_for(state="attached", timeout=10000)
    page.wait_for_timeout(1500)
    actual = calls.count("twitch_top_games")
    print(f"{width}x{height} status={status} games={actual} errors={errors}", flush=True)
    assert "twitch_status" in calls and actual == expected and not errors
    if expected:
        assert calls.index("twitch_status") < calls.index("twitch_top_games")
    page.close()


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() / "frontend"
    with sync_playwright() as pw:
        chromium = pw.chromium.launch()
        for w, h in [(390, 844), (1280, 720)]:
            for state, count in [
                (dict(configured=True, needsAuthorization=True, canMint=False, connected=False), 0),
                (dict(configured=True, needsAuthorization=False, canMint=True, connected=False), 1),
                (dict(configured=True, needsAuthorization=False, canMint=False, connected=True), 1),
                (dict(configured=False, needsAuthorization=False, canMint=False, connected=False), 0),
                (None, 0),
            ]:
                check(chromium, root, w, h, state, count)
        chromium.close()
