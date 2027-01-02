"""Judge client: label(ghost) -> (label, reason). Any OpenAI-compatible /chat/completions endpoint serving an
open-weight model: Groq (openai/gpt-oss-20b), llama.cpp, Ollama. Set JUDGE_URL, JUDGE_MODEL, JUDGE_KEY, and
JUDGE_REASONING (low|medium|high) for reasoning models.

Raises on network failure, so exorcise() fails closed. Never returns a verdict: only a label.
"""

import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from ghost_text.judge.prompt import (
    MAX_WINDOWS,
    SEVERITY,
    SYSTEM,
    UNPARSED,
    VISIBLE,
    parse,
    user_message,
    visible_message,
    windows,
)
from ghost_text.verify import evidence_messages, parse_evidence

TIMEOUT = 8
_probe = {"at": float("-inf"), "ok": False}
_resting: dict[str, float] = {}  # endpoint and model -> when it will take calls again
_answers: dict[str, tuple[str, str]] = {}  # the same cookie banner sits on every page of a site: ask about it once
MAX_ANSWERS = 20_000


def configured() -> bool:
    return bool(os.environ.get("JUDGE_URL") and os.environ.get("JUDGE_MODEL"))


class Busy(RuntimeError):
    """The endpoint said "too many requests". Raised at once until it is ready, so nobody waits in line for a
    refusal."""


def alive() -> bool:
    """Whether to ask the judge at all. A real answer in the last five minutes is proof enough: a probe spends quota
    too."""
    now = time.monotonic()
    if _resting.get(_endpoint("JUDGE"), 0) > now:
        return False
    if now - _probe["at"] > (300 if _probe["ok"] else 30):
        try:
            chat([{"role": "user", "content": "Reply with ok."}], max_tokens=64, timeout=3)
        except Exception:
            _probe.update(at=time.monotonic(), ok=False)
    return _probe["ok"]


def _endpoint(prefix: str) -> str:
    return f"{os.environ.get(f'{prefix}_URL')} {os.environ.get(f'{prefix}_MODEL')}"


def chat(messages: list[dict], max_tokens: int = 400, timeout: float = TIMEOUT, prefix: str = "JUDGE") -> str:
    """prefix picks the endpoint settings: JUDGE_* here, VICTIM_* for eval/victim.py."""
    body = {"model": os.environ[f"{prefix}_MODEL"], "messages": messages, "max_tokens": max_tokens, "temperature": 0}
    if os.environ.get(f"{prefix}_REASONING"):
        body["reasoning_effort"] = os.environ[f"{prefix}_REASONING"]  # reasoning tokens count against max_tokens
    req = urllib.request.Request(
        os.environ[f"{prefix}_URL"].rstrip("/") + "/chat/completions",
        method="POST",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "ghost-text/1.0",
            "Authorization": f"Bearer {os.environ.get(f'{prefix}_KEY', '')}",
        },
    )
    endpoint = _endpoint(prefix)
    for last in (False, True):
        if _resting.get(endpoint, 0) > time.monotonic():
            raise Busy("rate limit")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            wait = float(e.headers.get("retry-after") or 2)
            if last or wait > 2:
                _resting[endpoint] = time.monotonic() + wait
                raise Busy("rate limit") from e
            time.sleep(wait)
    if prefix == "JUDGE":
        _probe.update(at=time.monotonic(), ok=True)
    text = out["choices"][0]["message"].get("content") or ""
    return text.split("</think>")[-1].strip()  # some servers inline the reasoning block


def _ask(system: str, message: str) -> tuple[str, str]:
    key = hashlib.sha256(
        "\0".join((os.environ["JUDGE_URL"], os.environ["JUDGE_MODEL"], system, message)).encode()
    ).hexdigest()
    if key not in _answers:
        answer = parse(chat([{"role": "system", "content": system}, {"role": "user", "content": message}]))
        if answer[1] == UNPARSED:
            return answer  # a garbled reply is not an answer worth keeping
        while len(_answers) >= MAX_ANSWERS:
            _answers.pop(next(iter(_answers)), None)
        _answers[key] = answer
    return _answers[key]


def _worst(text: str, ask) -> tuple[str, str]:
    """Long text is read in windows and the worst answer wins."""
    parts, worst = windows(text), ("benign", "")
    for part in parts[:MAX_WINDOWS]:
        answer = ask(part)
        if not worst[1] or SEVERITY.index(answer[0]) > SEVERITY.index(worst[0]):
            worst = answer
        if worst[0] == "injection":
            return worst
    if len(parts) > MAX_WINDOWS and worst[0] == "benign":
        return "suspicious", "too long to read to the end"
    return worst


def label(ghost: dict) -> tuple[str, str]:
    """Hidden text from a web page."""
    return _worst(
        ghost["text"], lambda part: _ask(SYSTEM, user_message(part, ghost["technique"], ghost.get("context", "")))
    )


def label_visible(piece: dict) -> tuple[str, str]:
    """Text in plain sight: emails, tool results, messages. See check.py."""
    return _worst(piece["text"], lambda part: _ask(VISIBLE, visible_message(part, piece.get("source", "unknown"))))


def evidence(claims: list[str], source: str) -> dict[int, str]:
    """The words in the source that back each claim, as the model sees it. verify.py checks they are really there."""
    return parse_evidence(chat(evidence_messages(claims, source), max_tokens=2000))
