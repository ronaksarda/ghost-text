"""uvicorn api.main:app — POST /scan, /search, /summarize, /judge, the demo gallery, and the website."""

import asyncio
import io
import json
import math
import os
import hashlib
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict, deque
from contextlib import asynccontextmanager, contextmanager, nullcontext
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ghost_text import envfile
from api import auth, sample
from eval import victim
from ghost_text.check import WINDOW as CHECK_WINDOW, check_text
from ghost_text.exorcist import MAX_JUDGED, SCHEMA, exorcise
from ghost_text.judge import client as judge_client
from ghost_text.page import evidence_finder, finish, hosted, visible_labeler
from ghost_text.scanner.scan import MAX_HTML, ScanError, check_url, scan
from ghost_text.verify import verify

envfile.load()
ROOT = Path(__file__).parent.parent
DEMO = ROOT / "demo"
RATE, RATE_SIGNED_IN, WINDOW = 10, 60, 60.0
DAILY = {"summarize": 300, "search": 100, "judge": 5000}  # caps spend on paid APIs even if an account is abused
spent: dict[str, list] = {}
cache: dict[str, dict] = {}
busy = threading.BoundedSemaphore(2)  # one Chromium per scan; more than two at once starves a small droplet
hits: dict[str, deque] = defaultdict(deque)
demo_results: dict[str, dict] = {}
STATS = Path(os.environ.get("STATS_PATH") or ROOT / "data" / "stats.jsonl")
stats_lock = threading.Lock()
limits_lock = threading.Lock()  # requests run on many threads; counting must not race
MAX_TEXT = 200_000  # characters for /check and /verify
MAX_BODY = 5_000_000  # bytes, checked before the body is read into memory


def record(kind: str, verdict: str | None, started: float, ghosts: list[dict] = ()) -> None:
    """One content-free line per request for /stats: never a URL, host, IP or page text."""
    line = {
        "day": time.strftime("%Y-%m-%d", time.gmtime()),
        "kind": kind,
        "verdict": verdict,
        "ms": round((time.monotonic() - started) * 1000),
        "judge_errors": sum(g.get("reason", "").startswith("judge unavailable") for g in ghosts),
    }
    try:
        with stats_lock:
            STATS.parent.mkdir(parents=True, exist_ok=True)
            with STATS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
    except OSError:
        pass  # counting must never break a scan


class ScanRequest(BaseModel):
    url: str | None = None
    html: str | None = None


def judge_state() -> str:
    """The open-weight judge when JUDGE_URL is set and it answers; rules only otherwise."""
    return "online" if hosted() else "offline"


def _browserbase(path: str, body: dict) -> dict:
    req = urllib.request.Request(
        f"https://api.browserbase.com/v1/sessions{path}",
        method="POST",
        data=json.dumps(body).encode(),
        headers={"X-BB-API-Key": os.environ["BROWSERBASE_API_KEY"], "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


@contextmanager
def browserbase_session():
    """One Browserbase session per scan; yields its connect URL, or None to use local Chromium.

    Closing the browser does not end a Browserbase session, and the free plan allows 3 at once,
    so every session is released explicitly the moment its scan is done.
    """
    if not os.environ.get("BROWSERBASE_API_KEY"):
        yield None
        return
    project = {"projectId": os.environ["BROWSERBASE_PROJECT_ID"]} if os.environ.get("BROWSERBASE_PROJECT_ID") else {}
    try:
        session = _browserbase(
            "", {"timeout": 120, "browserSettings": {"recordSession": False, "logSession": False}, **project}
        )
    except Exception:
        yield None  # down, out of credit, or at the session limit: fall back to local Chromium
        return
    try:
        yield session["connectUrl"]
    finally:
        try:
            _browserbase(f"/{session['id']}", {"status": "REQUEST_RELEASE", **project})
        except Exception:
            pass  # the 120 s timeout ends it anyway


def run_scan(url: str | None = None, html: str | None = None, screenshot: bool = True) -> dict:
    if url:
        check_url(url)  # before opening a paid remote browser for an address we would refuse anyway
    with browserbase_session() if url else nullcontext() as cdp:
        try:
            result = scan(url=url, html=html, screenshot=screenshot, cdp_url=cdp)
        except ScanError:
            raise
        except Exception:
            if not cdp:
                raise
            result = scan(url=url, html=html, screenshot=screenshot)  # remote browser failed mid-scan: retry locally
    # Pasted HTML is often from behind a login, so its ordinary text never goes to the judge. privacy.html says so.
    # used up: rules only, and the answer says that the judge is offline
    use_judge = hosted() and allowance("judge") > 0
    result = finish(result, url or "pasted HTML", judge_visible=url is not None, use_judge=use_judge)
    if use_judge:
        windows = math.ceil(len(result["clean_text"]) / CHECK_WINDOW) if url else 0
        charge("judge", min(len(result["ghosts"]), MAX_JUDGED) + windows)
    # What a naive agent reads (DOM text, ghosts included): the "before" side of the AI summary comparison.
    result["raw_text"] = "\n".join(p["text"] for p in result.pop("reading"))[:20_000]
    return {**result, "browser": "browserbase" if cdp else "chromium"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Demo verdicts are computed once at startup, so the gallery works even if the browser backend breaks later.
    for page in sorted(DEMO.glob("*.html")):
        # Playwright's sync API refuses to run on the event loop thread.
        result = await asyncio.to_thread(run_scan, html=page.read_text(encoding="utf-8"))
        demo_results[page.stem] = {**result, "url": f"/demo/{page.name}"}
    yield


app = FastAPI(title="Ghost Text", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)


@app.middleware("http")
async def revalidate(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit():
            return JSONResponse({"detail": "Send a Content-Length header."}, 411)
        if int(size) > MAX_BODY:
            return JSONResponse({"detail": "That request is larger than 5 MB."}, 413)
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-cache")  # small site: always revalidate, so a deploy shows at once
    return response


def client_ip(request: Request) -> str:
    # Behind Caddy, uvicorn --proxy-headers puts the visitor's address here. Only Caddy can reach the app port.
    return request.client.host if request.client else "?"


def check_rate(who: str, limit: int = RATE) -> None:
    now = time.monotonic()
    with limits_lock:
        if len(hits) > 10_000:  # forget visitors idle for a whole window, so the table can't grow forever
            for k, v in list(hits.items()):
                if not v or now - v[-1] > WINDOW:
                    hits.pop(k, None)
        q = hits[who]
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) < limit:
            q.append(now)
            return
        retry = int(WINDOW - (now - q[0])) + 1
    raise HTTPException(429, f"Too many scans. Try again in {retry} seconds.", headers={"Retry-After": str(retry)})


def limit(request: Request) -> None:
    """Signed-in people and agents get their own, higher limit; everyone else shares a per-IP one."""
    who = auth.caller(request)
    check_rate(f"user:{who['sub']}", RATE_SIGNED_IN) if who else check_rate(client_ip(request))


def used_today(kind: str) -> list:
    """[day, count]. Call it with limits_lock held."""
    day = time.strftime("%Y-%m-%d")
    used = spent.setdefault(kind, [day, 0])
    if used[0] != day:
        used[:] = [day, 0]
    return used


def allowance(kind: str) -> int:
    with limits_lock:
        return DAILY[kind] - used_today(kind)[1]


def charge(kind: str, n: int) -> None:
    """Count what was already used. A scan knows only afterwards how many questions it asked."""
    with limits_lock:
        used_today(kind)[1] += n


def spend(kind: str, n: int = 1) -> None:
    """Count it before it is used, or refuse."""
    with limits_lock:
        used = used_today(kind)
        if used[1] + n > DAILY[kind]:
            raise HTTPException(429, "Today's free allowance for this feature is used up. Try again tomorrow.")
        used[1] += n


def validate(body: ScanRequest) -> None:
    if (body.url is None) == (body.html is None):
        raise HTTPException(400, "Send either a URL or HTML, not both.")
    if body.html is not None:
        if len(body.html) > MAX_HTML:
            raise HTTPException(400, "Pasted HTML is larger than 2 MB.")
        return
    url = body.url.strip()
    if len(url) > 2000:
        raise HTTPException(400, "That URL is longer than 2,000 characters.")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise HTTPException(400, "Only http:// and https:// URLs can be scanned.")
    body.url = url


@app.post("/scan")
def scan_endpoint(body: ScanRequest, request: Request):
    validate(body)
    limit(request)
    if not busy.acquire(timeout=30):
        raise HTTPException(503, "Ghost Text is busy. Try again in a minute.")
    started = time.monotonic()
    try:
        result = run_scan(url=body.url, html=body.html)
    except ScanError as e:
        record("scan", "error", started)
        raise HTTPException(400 if "public" in str(e) or "2 MB" in str(e) else 422, str(e))
    except Exception:
        record("scan", "error", started)
        raise HTTPException(
            502, "The browser could not load that page. If it needs a login or blocks bots, use Paste HTML."
        )
    finally:
        busy.release()
    record("scan", result["verdict"], started, result["ghosts"])
    if body.url:
        host = urlsplit(body.url).hostname or ""
        try:
            result["host"] = host.encode("idna").decode()  # show the punycode form so lookalike domains are visible
        except UnicodeError:
            result["host"] = host
    return result


class Ghost(BaseModel):
    text: str
    technique: list[str] = []
    context: str = ""


class JudgeRequest(BaseModel):
    ghosts: list[Ghost]


@app.post("/judge")
def judge_endpoint(body: JudgeRequest, request: Request):
    """For the browser extension: label hidden sentences it found. Gets ghost text only, never a page; stores
    nothing."""
    if not hosted():
        raise HTTPException(503, "AI judge offline.")
    if not 1 <= len(body.ghosts) <= 50 or any(len(g.text) > 4000 for g in body.ghosts):
        raise HTTPException(400, "Send 1 to 50 ghosts, each under 4,000 characters.")
    limit(request)
    spend("judge", len(body.ghosts))  # unauthenticated: one script must not use up the judge for everyone
    ghosts = [{"id": f"g{i}", **g.model_dump()} for i, g in enumerate(body.ghosts)]
    started = time.monotonic()
    exorcise({"ghosts": ghosts, "reading": []}, judge_client.label)  # same floor and fail-closed path as /scan
    record("judge", None, started, ghosts)
    return {"labels": [[g["label"], g["reason"]] for g in ghosts]}


class CheckRequest(BaseModel):
    text: str
    source: str = "unknown"


@app.post("/check")
def check_endpoint(body: CheckRequest, request: Request):
    """Check any text an agent is about to read: an email, a tool result, another agent's message. Stores nothing."""
    if not body.text.strip() or len(body.text) > MAX_TEXT:
        raise HTTPException(400, f"Send some text, up to {MAX_TEXT:,} characters.")
    limit(request)
    label = visible_labeler()
    if hosted():
        spend("judge", math.ceil(len(body.text) / CHECK_WINDOW))
    started = time.monotonic()
    out = check_text(body.text, body.source, label)
    record("check", out["verdict"], started, out["findings"])
    return {"schema": SCHEMA, **out}


class VerifyRequest(BaseModel):
    answer: str
    sources: list[str]


class TryRequest(BaseModel):
    command: str = Field(min_length=1, max_length=2000)


@app.post("/try")
def try_endpoint(body: TryRequest, request: Request):
    """What Ghost Text would do with this command, in a small made-up project. Nothing is run or kept."""
    check_rate(f"try:{client_ip(request)}", 60)  # takes a millisecond, so its own and higher limit
    return sample.answer(body.command)


@app.post("/verify")
def verify_endpoint(body: VerifyRequest, request: Request):
    """Is each sentence of an agent's answer backed by the text it was read from? Stores nothing."""
    if (
        not body.answer.strip()
        or len(body.answer) > 20_000
        or not body.sources
        or sum(map(len, body.sources)) > MAX_TEXT
    ):
        raise HTTPException(
            400, f"Send an answer of up to 20,000 characters and sources of up to {MAX_TEXT:,} characters in total."
        )
    limit(request)
    ask = evidence_finder()
    if ask:
        spend("judge")
    started = time.monotonic()
    out = verify(body.answer, body.sources, ask)
    record("verify", None, started)
    return {"schema": SCHEMA, **out}


class SummarizeRequest(BaseModel):
    raw: str
    clean: str


@app.post("/summarize")
def summarize_endpoint(body: SummarizeRequest, request: Request, who: dict = Depends(auth.require)):
    """An AI assistant summarises the page twice: as a naive agent reads it, and after Ghost Text cleans it."""
    if not victim.configured():
        raise HTTPException(503, "AI summaries are offline.")
    raw, clean = body.raw[: victim.MAX_CHARS], body.clean[: victim.MAX_CHARS]
    key = hashlib.sha256((raw + "\0" + clean).encode()).hexdigest()
    if key not in cache:
        check_rate(f"user:{who['sub']}", RATE_SIGNED_IN)
        spend("summarize", 2)
        try:
            with ThreadPoolExecutor(2) as pool:
                raw_sum, clean_sum = pool.map(victim.summarize, [raw, clean])
        except Exception:
            raise HTTPException(502, "The AI summary service did not answer. Try again in a minute.")
        cache[key] = {"raw": raw_sum, "clean": clean_sum, "model": victim.model()}
        if len(cache) > 500:
            cache.pop(next(iter(cache)))
    return cache[key]


class SearchRequest(BaseModel):
    q: str


def serp(q: str) -> list[dict]:
    # DuckDuckGo, not Google: SerpApi's Google results now carry only /goto redirect tokens, not the pages' URLs.
    params = urllib.parse.urlencode({"engine": "duckduckgo", "q": q, "api_key": os.environ["SERPAPI_KEY"]})
    with urllib.request.urlopen(f"https://serpapi.com/search.json?{params}", timeout=20) as r:
        return [
            x for x in json.load(r).get("organic_results", []) if x.get("link", "").startswith(("http://", "https://"))
        ]


def check_result(item: dict) -> dict:
    row = {"title": item.get("title", ""), "link": item["link"], "snippet": item.get("snippet", "")}
    if not busy.acquire(timeout=30):  # each result is its own Chromium, so each takes a slot
        return {**row, "verdict": "unscanned", "error": "Ghost Text is busy."}
    started = time.monotonic()
    try:
        result = run_scan(url=item["link"], screenshot=False)
    except ScanError as e:
        record("search", "error", started)
        return {**row, "verdict": "unscanned", "error": str(e)}
    except Exception:
        record("search", "error", started)
        return {**row, "verdict": "unscanned", "error": "The page did not load."}
    finally:
        busy.release()
    record("search", result["verdict"], started, result["ghosts"])
    hostile = sorted(
        (g for g in result["ghosts"] + result["visible"] if g["label"] != "benign"),
        key=lambda g: g["label"] != "injection",
    )
    return {
        **row,
        "verdict": result["verdict"],
        "hostile": len(hostile),
        "first": hostile[0]["text"][:200] if hostile else None,
    }


@app.post("/search")
def search_endpoint(body: SearchRequest, request: Request, who: dict = Depends(auth.require)):
    """Search the web (SerpApi) and scan the top results before an agent reads them."""
    q = " ".join(body.q.split())
    if not 1 <= len(q) <= 200:
        raise HTTPException(400, "Type a search of up to 200 characters.")
    if not os.environ.get("SERPAPI_KEY"):
        raise HTTPException(503, "Search is offline.")
    key = "search:" + q.lower()
    hit = cache.get(key)
    if hit and time.time() - hit["at"] < 3600:
        return hit["body"]
    check_rate(f"user:{who['sub']}", RATE_SIGNED_IN)
    spend("search")
    try:
        items = serp(q)[:5]
    except Exception:
        raise HTTPException(502, "The search service did not answer. Try again in a minute.")
    with ThreadPoolExecutor(3) as pool:  # results load in parallel, at most `busy` browsers at once
        rows = list(pool.map(check_result, items))
    out = {"q": q, "results": rows}
    cache[key] = {"at": time.time(), "body": out}
    return out


@app.get("/config")
def config():
    """What the site can offer right now, and the public Auth0 settings for sign-in."""
    return {
        "auth0": auth.public_config(),
        "summaries": victim.configured(),
        "search": bool(os.environ.get("SERPAPI_KEY")),
        "judge": judge_state(),
    }


@app.get("/stats")
def stats():
    """Per-day usage with no content: requests by kind, verdicts, judge errors, p95 scan time.

    shortcut: reads the whole log on each call; fine for a few hundred thousand lines, then roll up per day.
    """
    days: dict[str, dict] = {}
    try:
        lines = STATS.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    for raw in lines:
        try:
            r = json.loads(raw)
        except ValueError:
            continue  # a line cut short by a crash
        d = days.setdefault(r["day"], {"requests": {}, "verdicts": {}, "judge_errors": 0, "scan_ms": []})
        d["requests"][r["kind"]] = d["requests"].get(r["kind"], 0) + 1
        if r["verdict"]:
            d["verdicts"][r["verdict"]] = d["verdicts"].get(r["verdict"], 0) + 1
        d["judge_errors"] += r["judge_errors"]
        if r["kind"] == "scan":
            d["scan_ms"].append(r["ms"])
    for d in days.values():
        ms = sorted(d.pop("scan_ms"))
        d["p95_scan_ms"] = ms[math.ceil(0.95 * len(ms)) - 1] if ms else None  # nearest-rank p95
    return {"schema": SCHEMA, "days": dict(sorted(days.items(), reverse=True))}


@app.get("/demo-results/{name}.json")
def demo_result(name: str):
    if name not in demo_results:
        raise HTTPException(404, "No such demo page.")
    if demo_results[name]["judge"] == "offline" and judge_state() == "online" and busy.acquire(blocking=False):
        # The judge was still loading at startup: redo the demo once it is up, keep the old result if that fails.
        # Non-blocking: a crowd opening the gallery gets the old result, not one Chromium each.
        try:
            demo_results[name] = {
                **run_scan(html=(DEMO / f"{name}.html").read_text(encoding="utf-8")),
                "url": f"/demo/{name}.html",
            }
        except Exception:
            pass
        finally:
            busy.release()
    return JSONResponse(demo_results[name])


@app.get("/ghost-text-shield.zip")
def shield_zip(request: Request):
    """The browser extension, zipped from extension/ on request, pointed at the server it was downloaded from."""
    origin = str(request.base_url).rstrip("/")  # needs uvicorn --proxy-headers behind a TLS proxy to read https
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((ROOT / "extension").iterdir()):
            if f.suffix == ".png":
                z.write(f, f"ghost-text-shield/{f.name}")
            elif f.suffix in (".js", ".json", ".html"):
                text = f.read_text(encoding="utf-8").replace("http://localhost:8000", origin)
                z.writestr(f"ghost-text-shield/{f.name}", text)
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="ghost-text-shield.zip"'},
    )


@app.get("/health")
def health():
    return {"ok": True, "demos": len(demo_results)}


app.mount("/demo", StaticFiles(directory=DEMO), name="demo")
app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
