"""ghost-text show: a page on this computer with what the agent ran, read and was stopped from doing, as it happens.

It reads the plugin's timeline, or the log of a Guard. Only this computer can open it, and nothing leaves it.
"""

import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

MOST = 1500  # newest lines sent to the page


def _from_guard(e: dict) -> dict:
    """A line of Guard's log in the form of the plugin's timeline. It has no commands in it, by design."""
    if e["event"] == "read":
        return {
            "time": e["time"],
            "project": e.get("agent", ""),
            "tool": "read",
            "what": e["source"],
            "state": "cut" if e["removed"] else "read",
            "cut": e["removed"],
        }
    if e["event"] == "action":
        return {
            "time": e["time"],
            "project": e.get("agent", ""),
            "tool": e["tool"],
            "what": e["risk"],
            "state": {"allow": "ran", "ask": "asked", "block": "asked"}[e["action"]],
        }
    return {}


def entries(path: Path, *more: Path) -> list[dict]:
    """Oldest first. A question and what came of it share an id and become one entry."""
    if more:
        return sorted((e for p in (path, *more) for e in entries(p)), key=lambda e: str(e.get("time")))[-MOST:]
    out: list[dict] = []
    asked: dict[str, dict] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-MOST:]
    except OSError:
        return []
    for line in lines:
        try:
            e = json.loads(line)
            e = _from_guard(e) if "event" in e else e
        except (ValueError, KeyError, TypeError):
            continue  # cut short by a crash, or not ours
        if not e:
            continue
        before = asked.get(e.get("id") or "")
        if before and e["state"] != "asked":
            if before["state"] == "asked":
                before["ran"] = True  # it was asked about, and then it ran: a yes
            else:
                before["state"] = e["state"]  # a copy was made first, then it ran
            continue
        if e["state"] in ("asked", "kept") and e.get("id"):
            asked[e["id"]] = e
        out.append(e)
    return out


def serve(paths: list[Path], port: int = 8765, open_page: bool = True) -> None:
    page = (files("ghost_text") / "show.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            # another site's name pointed at this computer
            if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
                return self.send_error(403)
            if self.path == "/data":
                body, kind = json.dumps(entries(*paths)).encode(), "application/json"
            elif self.path == "/":
                body, kind = page, "text/html; charset=utf-8"
            else:
                return self.send_error(404)
            self.send_response(200)
            for name, value in (
                ("Content-Type", kind),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                (
                    "Content-Security-Policy",
                    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'",
                ),
            ):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    for p in (port, 0):  # taken: any free one
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            if p == 0:
                raise
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"{url}   (Ctrl+C to stop)", flush=True)
    if open_page:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
