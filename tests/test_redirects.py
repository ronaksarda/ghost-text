"""Every hop is checked before it is requested: two local servers, of which only the first counts as public."""

import http.server
import json
import subprocess
import threading
import time
import urllib.parse

import pytest

from ghost_text.scanner.scan import ScanError, scan

KINDS = ("iframe", "img", "css", "js", "fetch", "preflight", "beacon", "popup", "worker", "twice")


class Site:
    def __init__(self):
        self.hits, self.pages, site = [], {}, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                site.hits.append(self.path)
                where, _, query = self.path.partition("?to=")
                self.send_response(302 if where == "/go" else 200)
                self.send_header("Location", urllib.parse.unquote(query)) if where == "/go" else self.send_header(
                    "Content-Type", "text/html"
                )
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.end_headers()
                if where != "/go":
                    self.wfile.write(site.pages.get(self.path, "").encode())

            do_POST = do_OPTIONS = do_GET

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, path, host="127.0.0.1"):
        return f"http://{host}:{self.port}{path}"


def go(url):
    return "/go?to=" + urllib.parse.quote(url, safe="")


@pytest.fixture
def sites(monkeypatch):
    public, private = Site(), Site()

    def only_first(url):
        parts = urllib.parse.urlsplit(url)
        return parts.scheme in ("data", "blob", "about") or parts.port == public.port

    monkeypatch.setattr("ghost_text.scanner.guard.is_public_url", only_first)
    monkeypatch.setattr("ghost_text.scanner.scan.is_public_url", only_first)
    monkeypatch.setattr("ghost_text.scanner.scan.NO_LOCAL", "")  # the public server is a local one here
    private.pages["/"] = "<p>Private page.</p>"
    yield public, private
    public.server.shutdown()
    private.server.shutdown()


@pytest.fixture
def remote(tmp_path):
    """A browser somebody else started, as with cdp_url."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        program = p.chromium.executable_path
    browser = subprocess.Popen(
        [
            program,
            "--headless=new",
            "--no-sandbox",
            "--remote-debugging-port=0",
            f"--user-data-dir={tmp_path}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ready = tmp_path / "DevToolsActivePort"
    try:
        for _ in range(300):
            if ready.exists() and len(lines := ready.read_text().split()) == 2:
                break
            time.sleep(0.1)
        yield f"http://127.0.0.1:{lines[0]}"
    finally:
        browser.kill()
        browser.wait()


def page_with_every_kind(public, private):
    to = {k: go(private.url(f"/{k}")) for k in KINDS}
    to["twice"] = go(public.url(to["twice"]))
    return f"""<p>Hello.</p><iframe src="{to["iframe"]}"></iframe><img src="{to["img"]}"><img src="{to["twice"]}"><link rel="stylesheet" href="{to["css"]}">
        <script src="{to["js"]}"></script><script>
        fetch("{to["fetch"]}", {{mode: "no-cors"}}).catch(() => 0); fetch("{to["preflight"]}", {{headers: {{"x-a": "b"}}}}).catch(() => 0);
        navigator.sendBeacon("{to["beacon"]}", "x"); window.open("{to["popup"]}");
        new Worker(URL.createObjectURL(new Blob(["fetch('{public.url(to["worker"])}', {{mode: 'no-cors'}})"])));</script>"""


def check_all(public, private, **options):
    with pytest.raises(ScanError):
        scan(url=public.url(go(private.url("/"))), **options)
    public.pages["/page"] = page_with_every_kind(public, private)
    public.hits.clear()
    scan(url=public.url("/page"), **options)
    assert sum(h.startswith("/go") for h in public.hits) >= len(KINDS)  # the pieces were asked for, and sent on
    assert private.hits == []


def test_no_redirect_reaches_a_private_address(sites):
    check_all(*sites)


def test_nor_with_a_remote_browser(sites, remote):
    check_all(*sites, cdp_url=remote)


def test_public_redirects_still_work(sites):
    public, private = sites
    public.pages["/end"] = '<p>Arrived.</p><iframe src="/inner"></iframe>'
    public.pages["/inner"] = '<p style="display:none">Hidden in the frame.</p>'
    found = scan(url=public.url(go(public.url("/end", "localhost"))))
    assert any("Arrived." in piece["text"] for piece in found["reading"])
    # Same origin as the page we ended on, not the one we asked for, so the frame is read.
    assert [(g["text"], g["frame"]) for g in found["ghosts"]] == [
        ("Hidden in the frame.", public.url("/inner", "localhost"))
    ]
    assert found["unscannable"] == []


def test_pasted_html_cannot_preflight_or_prefetch_this_computer():
    private = Site()
    try:
        urls = [private.url("/prefetch", host) for host in ("127.0.0.1", "localhost", "a.localhost")]
        rules = json.dumps({"prefetch": [{"source": "list", "urls": urls, "eagerness": "immediate"}]})
        scan(
            html=f"""<p>x</p><script type="speculationrules">{rules}</script>
                      <script>fetch("{private.url("/preflight")}", {{headers: {{"x-a": "b"}}}}).catch(() => 0)</script>"""
        )
    finally:
        private.server.shutdown()
    assert private.hits == []
