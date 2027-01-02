"""SSRF guard: the browser may only talk to public internet hosts."""

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit


def is_public_url(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about"):
        return True  # no network involved
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, ValueError):  # ValueError: port out of range
        return False
    # Every address must be public, so a host with one private record can't slip through.
    return all(ipaddress.ip_address(info[4][0].split("%")[0]).is_global for info in infos)


async def guard_browser(browser) -> None:
    """Check every request of the whole browser before it leaves: pages, frames, popups, workers, and each step of a
    redirect, which
    Playwright's own page.route never shows. Call it before opening a page: a page's first requests are set up when it
    is made."""
    # not at the top: tools.py needs is_public_url, and Playwright is optional
    from playwright.async_api import Error as PlaywrightError

    cdp = await browser.new_browser_cdp_session()

    async def check(event):
        # shortcut: the browser looks the name up again when it connects, so an address that changes in between gets
        # through.
        # On a server, block private addresses at the network too.
        public = await asyncio.to_thread(is_public_url, event["request"]["url"])  # DNS lookups block
        try:
            if public:
                await cdp.send("Fetch.continueRequest", {"requestId": event["requestId"]})
            else:
                await cdp.send("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "BlockedByClient"})
        except PlaywrightError:
            pass  # the page gave up on this request, or the browser has closed

    cdp.on("Fetch.requestPaused", check)
    await cdp.send("Fetch.enable")
