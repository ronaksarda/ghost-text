"""What the plugin remembers, in small files on this computer: what a session has read, the log, and the timeline of
`ghost-text show`."""

import hashlib
import itertools
import json
import os
import re
import time
from pathlib import Path

from ghost_text import workspace

ROOT = Path(__file__).resolve().parent.parent.parent
DATA = Path(os.environ.get("CLAUDE_PLUGIN_DATA") or Path.home() / ".cache" / "ghost-text" / "plugin")

UNDO = "/ghost-text:undo"
ADDRESS = re.compile(
    r"(?:https?://|git@|ssh://)(?:[^\s/@\"'<>]+@)?([\w.-]+\.\w+)|([\w.+-]{1,64}@[\w-]{1,63}\.[\w.-]*\w)", re.I
)
TOKEN = re.compile(
    r"\b(?:sk|pk|rk|ghp|gho|ghs|github_pat|glpat|xox[abprs]|AKIA|AIza|hf|npm|pypi)[-_]?[A-Za-z0-9_\-]{14,}|(?i:\b(?:bearer|basic)\s+)[A-Za-z0-9._\-+/=]{12,}|(?<=://)[^\s/@:]+:[^\s/@]+(?=@)"
)
NAMED = re.compile(
    r"""((?:\b|_|--?)(?:[\w-]{0,40}(?:passw(?:or)?d|pwd|secret|token|api[-_]?key|access[-_]?key|credential)s?)["']?(?:\s*[=:]\s*|\s+)|\bauthorization["']?\s*:\s*(?:\w+\s+)?|\s(?:-u|--user)[\s=]+["']?[^\s:"']+:|\b(?:mysql\w*|mariadb)\b[^\n|;]*?\s-p|\bredis-cli\b[^\n|;]*?\s-a\s+)("[^"]*"|'[^']*'|[^\s"']+)""",
    re.I,
)

# Windows gives the same time for everything within 15 ms, and the order of the notes matters: a yes counts once
COUNT = itertools.count()


def session_folder(session: str) -> Path:
    return DATA / "sessions" / hashlib.sha256(session.encode("utf-8", "replace")).hexdigest()[:24]


def fingerprint(target: str) -> str:
    return hashlib.sha256(target.lower().encode()).hexdigest()[:16]  # the log never holds page text or addresses


def call_id(event: dict, folder: bool = True) -> str:
    """This very call and no other: capitals count, and the folder too unless a cd in the call may have changed it."""
    return hashlib.sha256(
        json.dumps(
            [event.get("tool_name"), event.get("tool_input"), event.get("cwd") if folder else ""], sort_keys=True
        ).encode("utf-8", "replace")
    ).hexdigest()[:24]


def addresses(text: str) -> dict[str, str]:
    """hash -> host or mail address"""
    found = {}
    for host, mail in ADDRESS.findall(text):
        target = (mail or host).lower()
        found[fingerprint(target)] = target
    return found


def remember(session: str, kind: str, **fields) -> None:
    folder = session_folder(session)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{time.time_ns()}-{next(COUNT):06}-{os.urandom(4).hex()}.json").write_text(
        json.dumps({"kind": kind, **fields}), encoding="utf-8"
    )


def history(session: str) -> dict:
    out = {"attacks": [], "seen": {}, "user": set(), "approved": set(), "asked": {}, "held": [], "let": None}
    for path in sorted(session_folder(session).glob("*.json")):
        try:
            e = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # being written right now, or cut short by a crash
        if e["kind"] == "let":
            out["let"] = e["call"]
            out["held"] = [c for c in out["held"] if c != e["call"]]
        elif e["kind"] == "held":
            out["held"].append(e["call"])
        elif e["kind"] == "asked":
            out["asked"][e["call"]] = e["risks"]
        elif e["kind"] == "approved":
            out["approved"] |= set(e["risks"])
        elif e["kind"] == "user":
            out["user"] |= set(e["targets"])
        elif e["kind"] == "read":
            out["seen"].update(dict.fromkeys(e["targets"], e["source"]))
        elif e["kind"] == "attack" and e["source"] not in out["attacks"]:
            out["attacks"].append(e["source"])
    return out


def _wait_for(f) -> None:
    """Until this process alone holds the file, two seconds at most. The system lets go of it by itself when the process
    ends."""
    for _ in range(200):
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError:
            time.sleep(0.01)


def audit(event: str, **fields) -> None:
    """One line for /ghost-text:report: where from, how much, what was decided. Never the text, a command or a full
    link."""
    path = DATA / "audit.jsonl"
    fields = {k: v.rpartition("@")[2] if k == "source" else v for k, v in fields.items()}  # a mail address is a person
    try:
        with (DATA / "audit.lock").open("a") as lock:
            _wait_for(lock)  # parallel calls: two processes appending at once lose lines on Windows
            if path.exists() and path.stat().st_size > 5_000_000:
                path.replace(path.with_suffix(".old.jsonl"))
            with path.open("a", encoding="utf-8", errors="replace") as f:
                f.write(
                    json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **fields})
                    + "\n"
                )
    except OSError:
        pass


def note(event: dict, state: str, **fields) -> None:
    """One line for /ghost-text:show. Unlike the audit log it says what was run, because the person wants to see that.
    Keys are blanked
    out, and it never leaves this computer."""
    line = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "id": event.get("tool_use_id", ""),
        "project": Path(event.get("cwd") or ".").name,
        "tool": event.get("tool_name", ""),
        "what": shown(event),
        "state": state,
        **fields,
    }
    path = DATA / "timeline.jsonl"
    try:
        with (DATA / "timeline.lock").open("a") as lock:
            _wait_for(lock)
            if path.exists() and path.stat().st_size > 2_000_000:
                path.replace(path.with_suffix(".old.jsonl"))
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
    except OSError:
        pass


def shown(event: dict) -> str:
    """What was run or opened, short and with keys blanked out."""
    tool, args = event.get("tool_name", ""), event.get("tool_input") or {}
    what = str(
        args.get("command")
        or args.get("file_path")
        or args.get("notebook_path")
        or args.get("url")
        or args.get("query")
        or args.get("pattern")
        or tool.replace("mcp__", "").replace("__", " ")
    )
    for name, value in workspace.secrets(event.get("cwd") or ".").items():
        what = what.replace(value, f"({name})")
    home = str(event.get("cwd") or "")
    what = (
        what[len(home) :].lstrip("/\\")
        if home and os.path.normcase(what).startswith(os.path.normcase(home) + os.sep)
        else what
    )
    # more is never shown, and these patterns are slow on long texts
    what = " ".join(NAMED.sub(lambda m: m[1] + "(key)", TOKEN.sub("(key)", readable(what[:1500]))).split())
    return what[:300] + "..." * (len(what) > 300)


def readable(text: str) -> str:
    # half a character: legal in JSON, but it can't be written to a file or given to the model
    return re.sub("[\ud800-\udfff]", "\ufffd", text)


def keep_removed(source: str, found: list[str]) -> None:
    """For the person, who may want to see or get back what was taken out. Claude is never pointed to it."""
    path = DATA / "removed.log"
    try:
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(path.with_suffix(".old.log"))
        with path.open("a", encoding="utf-8", errors="replace") as f:
            f.write("".join(f"{time.strftime('%F %T')}  {source}\n{text}\n\n" for text in found))
    except OSError:
        pass  # a full disk must not stop the cleaning


def write_error(e: Exception) -> None:
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with (DATA / "errors.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%F %T')} {type(e).__name__}: {e}\n")
    except OSError:
        pass
