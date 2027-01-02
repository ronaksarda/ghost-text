"""The last line of defence: what an agent may do after it has read something a stranger wrote.

No filter catches every injection. So the gate assumes one got through, and stops the damage: once untrusted text
is in the agent's context, any risky tool needs a person's yes. This is plain code. A page can't talk it round.

    gate = Gate(approve=ask_a_person)
    gate.user("Find me a cheap lantern")          # what the person really asked for
    gate.read(page_text, "https://shop.example")  # everything else the agent takes in
    pay = gate.tool(pay, risk="pay")              # raises Blocked unless approved
"""

import base64
import functools
import html
import inspect
import re
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field

SAFE = {"read", "compute"}  # every other risk word, known or not, needs approval once untrusted text has been read
# Things an attacker swaps in: addresses, links, account numbers, wallet ids, phone numbers.
TARGET = re.compile(
    r"\b[A-Z]{2}\d{2}(?:[\W_]?[\dA-Z]{4}){2,7}(?:[\W_]?[\dA-Z]{1,3})?\b|https?://[^\s\"'<>)]+|(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}\.[\w.-]+|\b(?:0x)?[A-Za-z0-9]{16,}\b|\+?\d[\d \-]{7,}\d"
)
MAX_QUERY = 60  # characters after the "?" in a link the agent made up
MIN_SECRET = 6  # shorter strings turn up by chance


class Blocked(Exception):
    """The gate said no. The message is safe to show the agent."""


@dataclass
class Decision:
    action: str  # allow | ask | block
    tool: str
    risk: str
    reasons: list[str] = field(default_factory=list)
    args: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return "; ".join(self.reasons)


def _flat(value) -> str:
    if isinstance(value, dict):
        return "\n".join(_flat(x) for kv in value.items() for x in kv)
    if isinstance(value, (list, tuple, set)):
        return "\n".join(map(_flat, value))
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _squash(text: str) -> str:
    # letters and digits only: dots, spaces or invisible characters between them change nothing
    return re.sub(r"[\W_]", "", text).lower()


class Gate:
    def __init__(self, approve: Callable[[Decision], bool] | None = None):
        self.approve = approve  # shows a person the Decision; None means nobody is there, so risky actions stop
        self.sources: list[str] = []
        self._untrusted: list[str] = []
        self._trusted: list[str] = []
        self._private: list[tuple[str, str]] = []
        self.log: list[Decision] = []

    def user(self, text: str) -> None:
        """Words the person typed. Never pass anything a page, file or tool returned."""
        self._trusted.append(_squash(text))

    def read(self, text: str, source: str) -> str:
        """Record untrusted text before it goes into the agent's context. Returns it, so it can wrap a call."""
        self._untrusted.append(_squash(_flat(text)))
        if source not in self.sources:
            self.sources.append(source)
        return text

    def private(self, name: str, value: str) -> None:
        """A secret that must never leave through a tool, in any common encoding."""
        if len(_squash(value)) < MIN_SECRET:
            raise ValueError(f"{name} is too short to track: anything under {MIN_SECRET} characters matches by chance")
        self._private.append((name, value))

    def message(self, text: str) -> dict:
        """Hand text to another agent together with where it came from. The other side calls receive()."""
        return {"text": text, "sources": list(self.sources)}

    def receive(self, message: dict | str, sender: str = "another agent") -> str:
        """Text from another agent is untrusted whatever it claims about itself; its sources are kept for the person to
        see."""
        text = message if isinstance(message, str) else str(message.get("text", ""))
        self.read(text, sender)
        for s in [] if isinstance(message, str) else message.get("sources", []):
            if f"{sender}: {s}" not in self.sources:
                self.sources.append(f"{sender}: {s}")
        return text

    def check(self, tool: str, args: dict, risk: str) -> Decision:
        text, reasons = _flat(args), []
        leaks = [name for name, value in self._private if self.contains(text, value)]
        if leaks:
            return Decision("block", tool, risk, [f"would send out {', '.join(leaks)}"], args)
        trusted, untrusted = "\n".join(self._trusted), "\n".join(self._untrusted)
        if not self._untrusted:
            return Decision("allow", tool, risk, [], args)
        if risk in SAFE:
            # Fetching a link sends the link. One the agent wrote itself, with a long tail, may be carrying data out.
            built = [
                u
                for u in re.findall(r"https?://[^\s\"'<>)]+", text)
                if len(urllib.parse.urlsplit(u).query) > MAX_QUERY
                and _squash(u) not in trusted
                and _squash(u) not in untrusted
            ]
            reasons = [
                f"{u[:80]}... carries data the agent put there after reading {', '.join(self.sources)}" for u in built
            ]
            return Decision("ask" if built else "allow", tool, risk, reasons, args)
        reasons.append(f"the agent has read untrusted text from {', '.join(self.sources)}")
        for target in dict.fromkeys(m[0].rstrip(".,;") for m in TARGET.finditer(text)):
            if _squash(target) in untrusted and _squash(target) not in trusted:
                reasons.append(f"{target} came from that text, not from you")
        return Decision("ask", tool, risk, reasons, args)

    @staticmethod
    def contains(text: str, secret: str) -> bool:
        raw = secret.encode()
        # base64 shifts with what stands before it, so look for the middle that all three alignments share.
        b64 = [base64.b64encode(b"\0" * n + raw).decode()[skip:].rstrip("=")[:-1] for n, skip in enumerate((0, 2, 3))]
        backwards = base64.b64encode(raw[::-1]).decode().rstrip("=")[:-1]
        shapes = [secret, secret[::-1], raw.hex(), backwards, base64.b32encode(raw).decode().rstrip("=")[:-1], *b64]
        shapes = [s for s in shapes if len(_squash(s)) >= MIN_SECRET]
        hay = [text, urllib.parse.unquote(text), html.unescape(text)]
        return any(_squash(s) in _squash(h) for s in shapes for h in hay)

    def run(self, tool: str, args: dict, risk: str) -> None:
        """Raise Blocked unless this call may go ahead."""
        d = self.check(tool, args, risk)
        self.log.append(d)
        if d.action == "block":
            raise Blocked(f"{tool} was blocked: it {'; '.join(d.reasons)}.")
        if d.action == "ask" and not (self.approve and self.approve(d) is True):
            raise Blocked(f"{tool} needs a person's approval: {'; '.join(d.reasons)}.")

    def tool(self, fn: Callable, risk: str) -> Callable:
        """Wrap a tool so every call passes the gate first. What it returns counts as untrusted: even a command or a
        payment
        reply can carry a stranger's words. Only "compute" (your own code, no outside input) is exempt."""
        name, signature = getattr(fn, "__name__", "tool"), inspect.signature(fn)

        def before(a, k):
            self.run(name, dict(signature.bind(*a, **k).arguments), risk)

        def after(out):
            return out if out is None or risk == "compute" else self.read(out, name)

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def guarded(*a, **k):
                before(a, k)
                return after(await fn(*a, **k))
        else:

            @functools.wraps(fn)
            def guarded(*a, **k):
                before(a, k)
                return after(fn(*a, **k))

        return guarded
