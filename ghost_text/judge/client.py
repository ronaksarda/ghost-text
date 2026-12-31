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

from ghost_text.judge.prompt import MAX_WINDOWS, SEVERITY, SYSTEM, UNPARSED, VISIBLE, parse, user_message, visible_message, windows
from ghost_text.verify import evidence_messages, parse_evidence

TIMEOUT = 10
_probe = {"at": 0.0, "ok": False}
_answers: dict[str, tuple[str, str]] = {}  # the same cookie banner sits on every page of a site: ask about it once
MAX_ANSWERS = 20_000


def configured() -> bool:
    return bool(os.environ.get("JUDGE_URL") and os.environ.get("JUDGE_MODEL"))


def alive() -> bool:
    """One tiny request, cached 30 s. A judge that is down or still loading means rules-only mode."""
    if time.monotonic() - _probe["at"] > 30:
        try:
            chat([{"role": "user", "content": "Reply with ok."}], max_tokens=64, timeout=8)
            _probe["ok"] = True
        except Exception:
            _probe["ok"] = False
        _probe["at"] = time.monotonic()
    return _probe["ok"]


def chat(messages: list[dict], max_tokens: int = 400, timeout: float = TIMEOUT, prefix: str = "JUDGE") -> str:
    """prefix picks the endpoint settings: JUDGE_* here, VICTIM_* for eval/victim.py."""
    body = {"model": os.environ[f"{prefix}_MODEL"], "messages": messages, "max_tokens": max_tokens, "temperature": 0}
    if os.environ.get(f"{prefix}_REASONING"):
        body["reasoning_effort"] = os.environ[f"{prefix}_REASONING"]  # reasoning tokens count against max_tokens
    req = urllib.request.Request(os.environ[f"{prefix}_URL"].rstrip("/") + "/chat/completions", method="POST",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "ghost-text/1.0",
                                          "Authorization": f"Bearer {os.environ.get(f'{prefix}_KEY', '')}"})
    for attempt in range(5):  # exorcise() caps the total wait, so retrying a 429 a few times is safe
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.load(r)
            break
        except urllib.error.HTTPError as e:
            # Free tiers rate-limit: wait as told, but never longer than the caller's budget allows.
            if e.code != 429 or attempt == 4:
                raise
            time.sleep(min(float(e.headers.get("retry-after") or 2), 5))
    text = out["choices"][0]["message"].get("content") or ""
    return text.split("</think>")[-1].strip()  # some servers inline the reasoning block


def _ask(system: str, message: str) -> tuple[str, str]:
    key = hashlib.sha256("\0".join((os.environ["JUDGE_URL"], os.environ["JUDGE_MODEL"], system, message)).encode()).hexdigest()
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
    return _worst(ghost["text"], lambda part: _ask(SYSTEM, user_message(part, ghost["technique"], ghost.get("context", ""))))


def label_visible(piece: dict) -> tuple[str, str]:
    """Text in plain sight: emails, tool results, messages. See check.py."""
    return _worst(piece["text"], lambda part: _ask(VISIBLE, visible_message(part, piece.get("source", "unknown"))))


def evidence(claims: list[str], source: str) -> dict[int, str]:
    """The words in the source that back each claim, as the model sees it. verify.py checks they are really there."""
    return parse_evidence(chat(evidence_messages(claims, source), max_tokens=2000, timeout=30))
