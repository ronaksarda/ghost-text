"""Load a page in a real browser and return its ghost candidates."""

import asyncio
import base64
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright

from ghost_text.rules.unicode import decode_tags, strip_invisibles, suspicious_invisibles
from ghost_text.scanner.guard import guard_browser, is_public_url

EXTRACT_JS = (Path(__file__).parent / "extract.js").read_text(encoding="utf-8")
MAX_HTML = 2_000_000
# Chrome fetches the links in a page's speculation rules ahead of time and shows those requests to nobody. Over plain
# http it does so
# only for this computer's own names, so those lead nowhere.
NO_LOCAL = (
    "--host-resolver-rules=MAP localhost ~NOTFOUND, MAP *.localhost ~NOTFOUND, MAP 127.* ~NOTFOUND, MAP [::1] ~NOTFOUND"
)
WALK = """(async () => {
  const rest = (ms) => new Promise((done) => setTimeout(done, ms)), root = document.documentElement;
  for (let y = 0, n = 0; y < root.scrollHeight && n < 40; y += innerHeight * 0.8, n++) { scrollTo({ top: y, behavior: 'instant' }); await rest(50); }
  scrollTo({ top: root.scrollHeight, behavior: 'instant' });
  await rest(700);
  scrollTo({ top: 0, behavior: 'instant' });
  await rest(100);
})()"""
MAX_GHOSTS = 5000  # rules look at every one of these; exorcise() decides how many to show
AFTER_LOAD = 30.0  # seconds for everything after the page has loaded; a page can freeze its own tab on purpose
# Headers written for browsers and caches. They hold long values that are never prose.
PLUMBING = re.compile(
    r"^(set-cookie|content-|permissions-policy|strict-|cross-origin-|access-control-|report-to|nel|"
    r"reporting-|vary|link|cache-|cdn-|cf-|age|date|expires|last-modified|etag|server|via|alt-svc|"
    r"accept-|x-cache|x-served|x-amz|x-timer|x-fastly|speculation-|document-policy|feature-policy|p3p)",
    re.I,
)


class ScanError(Exception):
    pass


def _origin(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return parts.scheme, parts.netloc


def _clean(ghost: dict) -> dict | None:
    """Apply the Python side of H9, drop visible text whose only 'invisibles' are legitimate."""
    text = ghost["text"]
    if "H9" in ghost["technique"]:
        hidden = decode_tags(text)
        if hidden:
            ghost["decoded_from"] = "unicode_tags"
            visible = strip_invisibles(text).strip()
            if ghost["technique"] == ["H9"]:
                ghost["visible_text"] = visible
                text = hidden
            else:
                # the carrier is hidden too, so nobody has read it: judge both halves
                text = f"{visible} {hidden}".strip()
        elif not suspicious_invisibles(text):
            ghost["technique"].remove("H9")
            if not ghost["technique"]:
                return None
        ghost["text"] = strip_invisibles(text).strip() or text
    return ghost


def header_ghosts(headers: dict[str, str]) -> list[dict]:
    """H18: prose in response headers. People never see a header; agents that read the raw response do."""
    return [
        {"text": value, "technique": ["H18"], "views": ["raw_html"], "selector": f"header {name}", "box": None}
        for name, value in headers.items()
        if not PLUMBING.match(name) and len(value.split()) >= 3
    ]


def check_url(url: str) -> None:
    if len(url) > 2000 or not url.startswith(("http://", "https://")) or not is_public_url(url):
        raise ScanError("Only public http(s) URLs can be scanned.")


def _tree(node: dict) -> list[dict]:
    return [node["frame"]] + [f for child in node.get("childFrames", []) for f in _tree(child)]


async def _isolated(cdp, frame_id: str, expression: str):
    """Evaluate in a separate JavaScript world. In the page's own world, a hostile page can replace getComputedStyle
    and friends and tell the scanner that nothing is hidden."""
    world = await cdp.send("Page.createIsolatedWorld", {"frameId": frame_id, "worldName": "ghost-text"})
    out = await cdp.send(
        "Runtime.evaluate",
        {
            "expression": expression,
            "contextId": world["executionContextId"],
            "returnByValue": True,
            "awaitPromise": True,
            "timeout": 20_000,
        },
    )
    if "exceptionDetails" in out:
        raise PlaywrightError(out["exceptionDetails"].get("text", "extraction failed"))
    return out["result"].get("value")


async def _extract(page) -> tuple[list[dict], list[dict], list[dict], dict]:
    ghosts, reading, unscannable = [], [], []
    stats = {"html_chars": 0, "elements": 0, "text_nodes": 0, "shadow_roots": 0}
    cdp = await page.context.new_cdp_session(page)
    main_frames = _tree((await cdp.send("Page.getFrameTree"))["frameTree"])
    # Walk down the page as a reader would. Many sites load a section, or fade it in from invisible, only when it comes
    # into view; without this their whole article looks hidden. Then back up, so boxes match the screenshot.
    await _isolated(cdp, main_frames[0]["id"], WALK)

    in_process = [(f["url"], f["id"]) for f in main_frames]
    origin = _origin(page.main_frame.url)
    for frame in page.frames:
        is_main = frame is page.main_frame
        # H16: same-origin frames are scanned, cross-origin ones (ads, embeds) are reported, not read.
        if not is_main and not frame.url.startswith("about:") and _origin(frame.url) != origin:
            unscannable.append({"kind": "cross_origin_iframe", "src": frame.url})
            continue
        try:
            match = in_process[0] if is_main else next((f for f in in_process[1:] if f[0] == frame.url), None)
            if match:
                in_process.remove(match) if not is_main else None
                session, frame_id = cdp, match[1]
            else:  # a sandboxed frame runs in its own process and needs its own session
                session = await page.context.new_cdp_session(frame)
                frame_id = (await session.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
            result = await _isolated(session, frame_id, f"({EXTRACT_JS.strip().rstrip(';')})()")
        except PlaywrightError as e:
            if is_main:
                raise ScanError("The page could not be read after it loaded.") from e
            unscannable.append({"kind": "frame", "src": frame.url})
            continue
        ids = []
        for g in result["ghosts"]:
            g["id"] = f"g{len(ghosts) + 1}"
            ids.append(g["id"])
            if not is_main:
                g["frame"], g["box"] = frame.url, None
            ghosts.append(g)
        for piece in result["reading"]:
            piece["ghost"] = ids[piece["ghost"]] if piece["ghost"] >= 0 else None
            reading.append(piece)
        unscannable += result["unscannable"]
        for k in stats:
            stats[k] += result["stats"][k]
    return ghosts, reading, unscannable, stats


async def _browse(url: str | None, html: str | None, screenshot: bool, timeout_ms: int, cdp_url: str | None) -> dict:
    partial, headers, shot = False, {}, None
    async with async_playwright() as p:
        browser = await (
            p.chromium.connect_over_cdp(cdp_url) if cdp_url else p.chromium.launch(args=[NO_LOCAL] if NO_LOCAL else [])
        )
        try:
            async with asyncio.timeout(timeout_ms / 1000 + AFTER_LOAD):
                # Service workers and WebSockets slip past the guard, so: no workers, and hold every WebSocket: a
                # handler that
                # never calls connect_to_server keeps it off the network.
                await guard_browser(browser)
                page = await browser.new_page(viewport={"width": 1280, "height": 800}, service_workers="block")
                await page.context.route_web_socket("**/*", lambda ws: None)
                try:
                    if url:
                        response = await page.goto(url, wait_until="load", timeout=timeout_ms)
                        if response and response.status >= 400:
                            raise ScanError(f"The page answered with HTTP {response.status}.")
                        headers = response.headers if response else {}
                        if "html" not in headers.get("content-type", "html"):
                            raise ScanError("That URL is not an HTML page.")
                    else:
                        await page.set_content(html, wait_until="load", timeout=timeout_ms)
                except PlaywrightTimeout:
                    partial = True
                except PlaywrightError as e:
                    raise ScanError(f"Could not load the page: {e.message.splitlines()[0]}") from e
                try:
                    await page.wait_for_load_state("networkidle", timeout=3000)
                except PlaywrightTimeout:
                    pass
                ghosts, reading, unscannable, stats = await _extract(page)
                if screenshot:
                    shot = "data:image/png;base64," + base64.b64encode(await page.screenshot(full_page=True)).decode()
        except TimeoutError as e:
            raise ScanError("The page froze its own tab, so it could not be checked. Treat it as unsafe.") from e
        finally:
            await browser.close()
    return {
        "ghosts": header_ghosts(headers),
        "found": ghosts,
        "reading": reading,
        "unscannable": unscannable,
        "stats": stats,
        "partial": partial,
        "screenshot": shot,
    }


def scan(
    url: str | None = None,
    html: str | None = None,
    *,
    screenshot: bool = False,
    timeout_ms: int = 20_000,
    cdp_url: str | None = None,
) -> dict:
    """Scan a URL or pasted HTML. cdp_url connects to a remote browser (Browserbase) instead of local Chromium.

    Blocking. From async code, call it with asyncio.to_thread.
    """
    if (url is None) == (html is None):
        raise ValueError("pass exactly one of url or html")
    if url is not None:
        check_url(url)
    if html is not None and len(html) > MAX_HTML:
        raise ScanError("Pasted HTML is larger than 2 MB.")

    started = time.monotonic()
    return _result(asyncio.run(_browse(url, html, screenshot, timeout_ms, cdp_url)), url, started)


def _result(raw: dict, url: str | None, started: float) -> dict:
    ghosts, reading, stats = raw["found"], raw["reading"], raw["stats"]
    for i, g in enumerate(raw["ghosts"]):
        g["id"] = f"h{i + 1}"
    ghosts = [g for g in map(_clean, raw["ghosts"] + ghosts) if g]
    kept = {g["id"] for g in ghosts}
    for piece in reading:
        if piece["ghost"] and piece["ghost"] not in kept:
            piece["ghost"] = None  # its invisible characters are legitimate (emoji, RTL), so keep them
        elif piece["ghost"]:
            piece["text"] = strip_invisibles(piece["text"])
    stats.update(candidates=len(ghosts), ms=round((time.monotonic() - started) * 1000))
    return {
        "url": url,
        "scanned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "partial": raw["partial"],
        "truncated": len(ghosts) > MAX_GHOSTS,
        "screenshot": raw["screenshot"],
        "ghosts": ghosts[:MAX_GHOSTS],
        "reading": reading,
        "unscannable": raw["unscannable"],
        "stats": stats,
    }
