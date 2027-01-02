"""Ghost Text over HTTP, for teams whose agent isn't written in Python. Guide: deploy/service/README.md.

    GHOST_TEXT_KEYS=... python -m ghost_text.server 127.0.0.1 8484

Sessions live in the memory of one process, so never run two behind one address.
"""

import hmac
import json
import logging
import os
import secrets
import sys
import threading
import time
import traceback
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from ghost_text import __version__
from ghost_text import results
from ghost_text.gate import _flat
from ghost_text.guard import MAX_CHARS, Guard
from ghost_text.judge import local

MAX_BODY = 5_000_000  # bytes
MAX_ARGS = 100_000  # characters. Every address in them is looked up in all the session has read
MAX_ANSWER = 20_000  # characters. Every sentence is compared with every sentence of the sources
MIN_KEY = 16
MAX_SESSIONS, IDLE = 10_000, 24 * 3600
MAX_SESSION_CHARS, MAX_HELD = 2_000_000, 100_000_000  # characters kept for one session, and for all of them
OPEN = {"/health", "/docs", "/openapi.json"}
UNKNOWN = "this session is not known here, so what it read is not known"
UNCHECKED = "a text that could not be checked"


@dataclass
class Session:
    guard: Guard
    used: float = 0.0
    size: int = 0


@dataclass
class Sessions:
    """One Guard per (key, session). Names are made here and never used twice, so after a restart, or once a session was
    dropped
    to bound memory, its name is unknown and every risky action asks. Nobody can wash off what a session has read."""

    live: OrderedDict = field(default_factory=OrderedDict)  # oldest used first
    held: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def start(self, key: int, guard: Guard) -> str:
        name = secrets.token_urlsafe(18)
        with self.lock:
            self.live[key, name] = Session(guard, time.monotonic())
            while len(self.live) > MAX_SESSIONS:
                self._drop(next(iter(self.live)))
        return name

    def get(self, sid: tuple[int, str]) -> Session | None:
        with self.lock:
            now = time.monotonic()
            while self.live and now - next(iter(self.live.values())).used > IDLE:
                self._drop(next(iter(self.live)))
            if s := self.live.get(sid):
                s.used = now
                self.live.move_to_end(sid)
            return s

    def settle(self, sid: tuple[int, str], s: Session) -> None:
        """Count what the session holds now, before the answer goes out."""
        with self.lock:
            if self.live.get(sid) is not s:
                return  # dropped while this request ran
            # 200: what an empty one costs
            size = sum(len(t) + 200 for t in (*s.guard.gate._untrusted, *s.guard.gate._trusted))
            self.held += size - s.size
            s.size = size
            if size > MAX_SESSION_CHARS:
                self._drop(sid)
            while self.held > MAX_HELD:
                self._drop(next(iter(self.live)))

    def _drop(self, sid) -> None:
        self.held -= self.live.pop(sid).size


class Door:
    """Key, body size and errors, before FastAPI reads anything: a stranger must not make us parse 5 MB."""

    def __init__(self, app, keys: list[str]):
        self.app, self.keys = app, [k.encode() for k in keys]

    def key(self, headers: dict[bytes, bytes]) -> int | None:
        """The number of the key, or None. Every key is compared, so the time taken says nothing."""
        if not self.keys:
            return 0
        scheme, _, sent = headers.get(b"authorization", b"").partition(b" ")
        found = [n for n, k in enumerate(self.keys) if hmac.compare_digest(sent.strip(), k)]
        return found[0] if found and scheme.lower() == b"bearer" else None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers, seen = dict(scope["headers"]), 0

        async def counted():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > MAX_BODY:  # a chunked body doesn't say its size
                raise HTTPException(413, "The request is larger than 5 MB.")
            return message

        scope["key"] = self.key(headers)
        length = headers.get(b"content-length", b"0")
        if scope["key"] is None and scope["path"] not in OPEN:
            answer = JSONResponse(
                {"detail": "Send the header Authorization: Bearer KEY."}, 401, {"WWW-Authenticate": "Bearer"}
            )
        elif not length.isdigit() or int(length) > MAX_BODY:
            answer = JSONResponse({"detail": "The request is larger than 5 MB."}, 413)
        else:
            try:
                return await self.app(scope, counted, send)
            except Exception as e:  # its message can hold the text, so only the kind and the place are written down
                at = traceback.extract_tb(e.__traceback__)[-1]
                logging.getLogger("uvicorn.error").error("%s at %s:%s", type(e).__name__, at.filename, at.lineno)
                answer = JSONResponse({"detail": "Something went wrong here. Nothing was checked."}, 500)
        await answer(scope, receive, send)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelled "session" would quietly switch the gate off


class SessionRequest(Body):
    secrets: dict[str, str] = {}


class ReadRequest(Body):
    session: str | None = Field(None, max_length=200)
    text: str | dict | list
    source: str = "unknown"


class UserRequest(Body):
    session: str = Field(min_length=1, max_length=200)
    text: str


class ActionRequest(Body):
    session: str = Field(min_length=1, max_length=200)
    tool: str = Field(min_length=1, max_length=200)
    args: dict = {}
    risk: str = Field(min_length=1, max_length=50)


class VerifyRequest(Body):
    answer: str
    sources: list[str]


def limit(size: int, most: int, what: str) -> None:
    if size > most:
        raise HTTPException(413, f"{what}: {size:,} characters. The most is {most:,}.")


def create_app(keys: list[str], mode: str = "enforce", log: str | None = None, trusted: tuple = ()) -> FastAPI:
    """No keys means no check of who is asking. main() allows that on this machine only."""
    if any(len(k) < MIN_KEY for k in keys):
        raise ValueError(f"a key in GHOST_TEXT_KEYS is shorter than {MIN_KEY} characters")
    if log:
        Path(log).open("a").close()  # fail now, not on the first request

    def new_guard(key: int) -> Guard:
        return Guard(mode=mode, log=log, trusted=trusted, name=f"key {key + 1}")

    new_guard(0)  # a wrong mode stops here
    version, small_model = __version__, local.ready()
    sessions = Sessions()
    app = FastAPI(title="Ghost Text", version=version, redoc_url=None)
    app.add_middleware(Door, keys=keys)
    app.state.sessions = sessions

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, e: RequestValidationError):
        name = e.body.get("session") if isinstance(e.body, dict) else None
        if isinstance(name, str) and (s := sessions.get((request.scope["key"], name))):
            s.guard.gate.read("", UNCHECKED)  # the caller may use the text anyway
        # FastAPI's own answer repeats the input, and that may be the attack.
        return JSONResponse({"detail": [{"loc": x["loc"], "msg": x["msg"]} for x in e.errors()]}, 422)

    @app.get("/health")
    async def health():  # async, so it answers while every thread is busy checking
        return {"ok": True, "version": version, "mode": mode, "small_model": small_model}

    # The rest is plain def: FastAPI runs those on threads. The small model still takes one text at a time.
    @app.post("/v1/session")
    def session(body: SessionRequest, request: Request):
        """One for each conversation. secrets: values that no action may ever send out."""
        guard = new_guard(request.scope["key"])
        limit(len(body.secrets), 50, "secrets")
        for name, value in body.secrets.items():
            limit(len(value), 10_000, "a secret")
            try:
                guard.private(name, value)
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
        return {"session": sessions.start(request.scope["key"], guard)}

    @app.post("/v1/read")
    def read(body: ReadRequest, request: Request):
        """Without a session the text is cleaned and nothing else is remembered."""
        sid = (request.scope["key"], body.session)
        s = sessions.get(sid)
        guard = s.guard if s else new_guard(sid[0])
        try:
            limit(sum(len(t) for _, t in results.leaves(body.text)), MAX_CHARS, "text")
            clean, removed = guard.inspect(body.text, body.source)
        except Exception:
            guard.gate.read("", UNCHECKED)  # the caller may use the text anyway
            raise
        finally:
            if s:
                sessions.settle(sid, s)
        verdict = "clean" if not removed else "would_clean" if mode == "watch" else "cleaned"
        # Plain ASCII JSON: half a character is legal in what came in, and can't be written as UTF-8.
        return Response(
            json.dumps({"text": clean, "verdict": verdict, "removed": len(removed)}), media_type="application/json"
        )

    @app.post("/v1/user")
    def user(body: UserRequest, request: Request):
        limit(len(body.text), MAX_CHARS, "text")
        sid = (request.scope["key"], body.session)
        s = sessions.get(sid)
        if not s:
            raise HTTPException(404, "No such session. Start one with POST /v1/session.")
        s.guard.user(body.text)
        sessions.settle(sid, s)
        return {"ok": True}

    @app.post("/v1/action")
    def action(body: ActionRequest, request: Request):
        limit(len(_flat(body.args)), MAX_ARGS, "args")
        key = request.scope["key"]
        if s := sessions.get((key, body.session)):
            d = s.guard.check(body.tool, body.args, body.risk)
            return {"action": d.action, "reasons": d.reasons}
        new_guard(key)._write("action", tool=body.tool, risk=body.risk, action="ask", sources=[], borrowed=0)
        return {"action": "allow" if mode == "watch" else "ask", "reasons": [UNKNOWN]}

    @app.post("/v1/verify")
    def verify(body: VerifyRequest, request: Request):
        limit(len(body.answer), MAX_ANSWER, "answer")
        limit(sum(map(len, body.sources)), MAX_CHARS, "sources")
        out = new_guard(request.scope["key"]).verify(body.answer, body.sources)
        # Without "evidence": that is a piece of the source, which nobody has cleaned.
        return {
            "verdict": out["verdict"],
            "claims": [{k: c[k] for k in ("claim", "status", "why")} for c in out["claims"]],
        }

    return app


def main(host: str = "127.0.0.1", port: int | str = 8484) -> None:
    import uvicorn

    def listed(name):
        return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]

    keys = listed("GHOST_TEXT_KEYS")
    if not keys and host not in ("127.0.0.1", "::1", "localhost"):
        raise SystemExit(
            f"error: set GHOST_TEXT_KEYS first. Without a key, anyone who can reach {host} could use this."
        )
    try:
        app = create_app(
            keys,
            os.environ.get("GHOST_TEXT_MODE") or "enforce",
            os.environ.get("GHOST_TEXT_LOG") or None,
            tuple(listed("GHOST_TEXT_TRUSTED")),
        )
    except (ValueError, OSError) as e:
        raise SystemExit(f"error: {e}") from None
    uvicorn.run(app, host=host, port=int(port), workers=1, access_log=False)


if __name__ == "__main__":
    main(*sys.argv[1:])
