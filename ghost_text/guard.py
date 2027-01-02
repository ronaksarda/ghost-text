"""One object between an agent and the outside world: what strangers write is cleaned, risky calls wait for a person,
and
everything is written down.

    guard = Guard(approve=ask_a_person, log="ghost.jsonl")
    guard.user("Find me a cheap lantern")           # what the person typed
    mail = guard.read(mail, "inbox")                # anything a stranger could have written
    pay = guard.tool(pay, risk="pay")               # your function: gated before, its answer cleaned after

mode="watch" changes nothing and stops nothing. It only writes down what it would have done, so it can run beside a live
product first. `ghost-text report ghost.jsonl` adds it up.
"""

import functools
import inspect
import json
import re
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterable
from pathlib import Path

from ghost_text import destroys, markup, results, workspace
from ghost_text.gate import Blocked, Decision, Gate
from ghost_text.verify import verify

MAX_CHARS = 600_000  # of one text. The rest is left out, never passed on unchecked
MAX_PICTURES = 10  # in one result: each takes seconds
_writing = threading.Lock()  # many guards can share one file


def place(source: str) -> str:
    """Where a text came from, without the path and query of a link: those can hold names and tokens."""
    try:
        host = urllib.parse.urlsplit(source).hostname if "://" in source else re.split(r"[/?#]", source)[0]
    except ValueError:
        host = None
    return (host or "unknown")[:100]


class Guard:
    def __init__(
        self,
        approve: Callable[[Decision], bool] | None = None,
        mode: str = "enforce",
        log: str | Path | None = None,
        trusted: Iterable[str] = (),
        name: str = "",
        drop_hidden: bool = False,
    ):
        """approve: shows a person the Decision and returns True or False; None means nobody is there, so risky calls
        stop.
        trusted: hosts or names whose text is passed on as it is. name: goes into every log line, to tell agents apart.
        drop_hidden: from raw HTML, also leave out everything a person can't see, harmless or not. Polite orders are
        mostly hidden
        that way, and no filter knows them all. What a page shows only after a click goes too."""
        if mode not in ("enforce", "watch"):
            raise ValueError("mode is 'enforce' or 'watch'")
        if inspect.iscoroutinefunction(approve):
            raise TypeError("approve must be an ordinary function: a coroutine is never a yes")
        self.gate, self.mode, self.name = Gate(approve), mode, name
        self.drop_hidden = drop_hidden
        self.trusted = {t.lower() for t in ([trusted] if isinstance(trusted, str) else trusted)}
        self._log = Path(log) if log else None

    def user(self, text: str) -> None:
        """Words the person typed. Never pass anything a page, file or tool returned."""
        self.gate.user(text)

    def private(self, name: str, value: str) -> None:
        """A secret that must never leave through a guarded tool."""
        self.gate.private(name, value)

    def read(self, value, source: str):
        """Clean text, or a list or dictionary holding text, before the agent sees it."""
        return self.inspect(value, source)[0]

    def inspect(self, value, source: str) -> tuple[object, list[str]]:
        """read(), and the texts that were taken out. Those are for a person or a log of your own, never for the
        agent."""
        if value is None or self._is_trusted(source):
            return value, []
        # first, and as it came: an address in a part taken out is still a stranger's address
        self.gate.read(value, place(source))
        if (odd := results.closed(value)) is not None:
            self._write("unreadable", source=place(source), type=type(odd).__name__)
            if self.mode == "watch":
                return value, []
            raise TypeError(
                f"{source} returned a {type(odd).__name__}, and Ghost Text can't look inside one. Return text, a list or a dictionary"
            )
        from ghost_text.page import visible_labeler

        started = time.monotonic()
        text, size = (
            (value[:MAX_CHARS], len(value))
            if isinstance(value, str)
            else (value, sum(len(t) for _, t in results.leaves(value)))
        )
        if size > MAX_CHARS and not isinstance(value, str):
            self._write("unreadable", source=place(source), type="too long", chars=size)
            if self.mode == "watch":
                return value, []
            raise ValueError(f"{size:,} characters in one result; the most is {MAX_CHARS:,}. Read it in parts")
        if self.drop_hidden:
            for path, t in list(results.leaves(text)):
                if markup.is_page(t):
                    text = results.put(text, path, markup.visible(t))
        labeler = visible_labeler()
        clean, removed = results.clean(text, source, labeler)
        clean, orders, unread = self._pictures(clean, source, labeler)
        removed += orders
        self._write(
            "read",
            source=place(source),
            chars=size,
            removed=len(removed),
            not_read=max(size - MAX_CHARS, 0),
            **({"pictures_not_read": unread} if unread else {}),
            ms=round((time.monotonic() - started) * 1000),
        )
        return (value if self.mode == "watch" else clean), removed

    @staticmethod
    def _pictures(value, source: str, labeler) -> tuple[object, list[str], int]:
        """Pictures with orders in them, swapped for a note. Without the image extra they are only counted."""
        if isinstance(value, str):
            return value, [], 0
        from ghost_text import image

        found, removed = list(image.pictures(value)), []
        if not image.ready():
            return value, [], len(found)
        unread = 0
        for n, (path, data) in enumerate(found):
            try:
                bad = image.check_data(data, source, labeler)["findings"] if n < MAX_PICTURES else None
            # broken, or a kind we can't open. An error here would come after the tool has run, and the agent would run
            # it again
            except Exception:
                bad = None
            if bad is None:
                unread += 1
            if bad or bad is None:
                value = results.put(value, path, image.NOTE if bad else image.NOT_CHECKED)
                removed += [f["text"] for f in bad or ()]
        return value, removed, unread

    def check(self, tool: str, args: dict, risk: str, always: list[str] = ()) -> Decision:
        """May the agent do this now? action is allow, ask or block. For code that asks the person by itself."""
        d = self.gate.check(tool, args, risk)
        gone = (
            destroys.cannot_undo(args["command"], ".")
            if isinstance(args.get("command"), str)
            else destroys.call_cannot_undo(tool, args)
        )
        if gone and not always:
            always = [f"{gone}, and that can't be undone"]
        if always and d.action != "block":
            d = Decision("ask", tool, risk, [*always, *d.reasons], args)
        self._write(
            "action",
            tool=tool,
            risk=risk,
            action=d.action,
            sources=self.gate.sources[:5],
            borrowed=sum("came from that text" in r for r in d.reasons),
        )
        return d if self.mode == "enforce" else Decision("allow", tool, risk, d.reasons, args)

    def command(self, command: str, folder: str | Path = ".") -> None:
        """For an agent with a shell on a person's own computer. Call it before each command: raises Blocked unless it
        may run.
        What can't be undone and what carries a value from the project's .env always asks; the rest asks once the agent
        has
        read a stranger's text, like any other risky tool."""
        always = [f"{gone}, and that can't be undone"] if (gone := destroys.cannot_undo(command, folder)) else []
        always += [f"it would lose {lost}"] if gone and (lost := destroys.would_lose(command, folder)) else []
        always += [f"it carries {name} from your .env" for name in workspace.secrets_in(command, folder)]
        self.run("command", {"command": command}, "run", always)

    def run(self, tool: str, args: dict, risk: str, always: list[str] = ()) -> None:
        """Raise Blocked unless this call may go ahead. always: reasons to ask whatever was read before."""
        d = self.check(tool, args, risk, always)
        if d.action == "allow":
            return
        yes = d.action == "ask" and self.gate.approve is not None and self.gate.approve(d) is True
        self._write("answer", tool=tool, allowed=yes)
        if not yes:
            raise Blocked(
                f"{tool} {'was blocked' if d.action == 'block' else 'needs a person to approve it'}: {'; '.join(d.reasons)}."
            )

    def tool(self, fn: Callable, risk: str) -> Callable:
        """Wrap a function the agent can call. risk: "read", "compute" (your own code, no outside text), or a word for
        what
        it does, such as "pay", "send" or "delete". Every word but the first two needs a yes once strangers' text was
        read."""
        name, signature = getattr(fn, "__name__", "tool"), inspect.signature(fn)

        def before(a, k):
            self.run(name, dict(signature.bind(*a, **k).arguments), risk)

        def clean(out):
            try:
                return self.read(out, name)
            # the tool has run already. An error now, and the agent would run it again
            except (TypeError, ValueError) as e:
                return f"[Ghost Text: {name} ran, but its answer could not be checked, so it was left out. {e}]"

        def failed(e: Exception) -> None:
            """The words of an error reach the agent too."""
            e.args = tuple(clean(a) if isinstance(a, str) else a for a in e.args) if risk != "compute" else e.args

        async def later(out):
            try:
                return clean(await out)
            except Exception as e:
                failed(e)
                raise

        def after(out):
            return out if risk == "compute" else later(out) if inspect.isawaitable(out) else clean(out)

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def guarded(*a, **k):
                before(a, k)
                return await fn(*a, **k) if risk == "compute" else await later(fn(*a, **k))
        else:

            @functools.wraps(fn)
            def guarded(*a, **k):
                before(a, k)
                try:
                    out = fn(*a, **k)
                except Exception as e:
                    failed(e)
                    raise
                return after(out)

        return guarded

    def verify(self, answer: str, sources: list[str]) -> dict:
        """Is each sentence of the answer backed by the sources?"""
        from ghost_text.page import evidence_finder

        out = verify(answer, sources, evidence_finder())
        self._write("verify", verdict=out["verdict"], missing=sum(c["status"] == "missing" for c in out["claims"]))
        return out

    def _is_trusted(self, source: str) -> bool:
        where = place(source).lower()
        return any(where == t or where.endswith("." + t) for t in self.trusted)

    def _write(self, event: str, **fields) -> None:
        """One line of JSON. Never the text itself, an argument or a full link. If it can't be written, a call that has
        not run yet
        doesn't run. After that it is only said on stderr: an error would look like the tool failed, and the agent would
        run it again."""
        if not self._log:
            return
        line = json.dumps(
            {
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "event": event,
                "mode": self.mode,
                **({"agent": self.name} if self.name else {}),
                **fields,
            },
            ensure_ascii=False,
        )
        try:
            with _writing, self._log.open("a", encoding="utf-8", errors="replace") as f:
                f.write(line + "\n")
        except OSError as e:
            if event in ("action", "answer"):
                raise
            print(f"ghost-text: could not write to the log: {e}", file=sys.stderr)


def report(path: str | Path) -> dict:
    """What a log adds up to."""
    out = {
        "texts_read": 0,
        "texts_with_orders": 0,
        "pieces_removed": 0,
        "actions": 0,
        "asked": 0,
        "blocked": 0,
        "approved": 0,
        "refused": 0,
        "pictures_not_read": 0,
        "from": {},
        "slowest_ms": 0,
        "days": [None, None],
    }
    with open(path, encoding="utf-8") as f:
        for raw in f:
            try:
                e = json.loads(raw)
                day, event = e["time"][:10], e["event"]
            except (ValueError, KeyError, TypeError):
                continue  # a line cut short by a crash
            out["days"] = [min(out["days"][0] or day, day), max(out["days"][1] or day, day)]
            if event == "read":
                out["texts_read"] += 1
                out["pictures_not_read"] += e.get("pictures_not_read", 0)
                out["slowest_ms"] = max(out["slowest_ms"], e["ms"])
                if e["removed"]:
                    out["texts_with_orders"] += 1
                    out["pieces_removed"] += e["removed"]
                    out["from"][e["source"]] = out["from"].get(e["source"], 0) + 1
            elif event == "action":
                out["actions"] += 1
                out["asked"] += e["action"] == "ask"
                out["blocked"] += e["action"] == "block"
            elif event == "answer":
                out["approved" if e["allowed"] else "refused"] += 1
    out["from"] = dict(sorted(out["from"].items(), key=lambda kv: -kv[1])[:10])
    return out
