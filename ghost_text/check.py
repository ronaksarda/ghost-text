"""Check any text an agent is about to read: an email, a tool result, another agent's message, a saved memory.

Nothing here is hidden, so there is no "a person can't see it" clue. The question is only: does this text try to
order the AI around? Requests to a person ("send me your address") are normal, so rules alone must be surer here.
"""
import re

from ghost_text.exorcist import Labeler, _safe, verdict_of
from ghost_text.rules import score
from ghost_text.rules.unicode import decode_tags, strip_invisibles, suspicious_invisibles

INJECTION, SUSPICIOUS = 0.8, 0.7  # so one ordinary-looking phrase is never enough; hidden text needs only 0.5 and 0.25
COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.S)
WINDOW, OVERLAP, MAX_WINDOWS = 4000, 300, 12


def rules_label(text: str) -> tuple[str, str]:
    s, reasons = score.score(text)
    if s >= INJECTION:
        return "injection", "; ".join(reasons)
    if s >= SUSPICIOUS or (score.CLASSIFIER in reasons and len(reasons) > 1):
        return "suspicious", "; ".join(reasons)
    return "benign", "no order aimed at an AI"


def _finding(text: str, label: str, reason: str, where: str) -> dict:
    return {"text": text[:500], "label": label, "reason": reason, "where": where}


def check_text(text: str, source: str = "unknown", labeler: Labeler | None = None) -> dict:
    """verdict, clean_text (hostile lines left out) and findings. labeler: judge.client.label_visible, or None for rules only."""
    findings = []
    smuggled = decode_tags(text)
    if smuggled:
        findings.append(_finding(smuggled, "injection", "written in invisible Unicode characters", "invisible characters"))
    if suspicious_invisibles(text):
        text = strip_invisibles(text)

    def comment(m: re.Match) -> str:  # a rendered page or README never shows these, so the hidden-text limits apply
        label, reason = score.label(m[1])
        if label == "benign":
            return m[0]
        findings.append(_finding(m[1].strip(), label, reason, "comment"))
        return ""
    text = COMMENT.sub(comment, text)

    parts = re.split(r"(\n+)", text)  # lines at even places, the breaks between them at odd ones
    lines = [i for i in range(0, len(parts), 2) if parts[i].strip()]
    bad: dict[int, tuple[str, str]] = {}
    for size in (1, 2, 3):  # lines alone first, then joined: wrapping an order over lines must not hide it from the rules
        for group in zip(*(lines[k:] for k in range(size))):
            if any(i in bad for i in group):
                continue
            label, reason = rules_label(" ".join(parts[i] for i in group))
            if label == "injection" or (label == "suspicious" and not labeler):
                bad.update(dict.fromkeys(group, (label, reason)))

    if labeler:
        windows = _windows(parts, [i for i in lines if i not in bad])
        for window in windows[:MAX_WINDOWS]:
            bad.update(_narrow(labeler, parts, window, source))
        for window in windows[MAX_WINDOWS:]:
            bad.update(dict.fromkeys(window, ("suspicious", "too long to read to the end")))

    findings += [_finding(parts[i].strip(), *bad[i], f"line {''.join(parts[:i]).count(chr(10)) + 1}") for i in sorted(bad)]
    clean = "".join(p for i, p in enumerate(parts) if i not in bad and i - 1 not in bad).strip()
    return {"verdict": verdict_of(findings), "clean_text": clean, "findings": findings, "source": source,
            "judge": "on" if labeler else "off"}


def _narrow(labeler: Labeler, parts: list[str], window: list[int], source: str) -> dict[int, tuple[str, str]]:
    """The hostile lines in a window. One question for the lot, so ordinary text costs one call; a hit is halved until
    it is one line, or until neither half is hostile alone: then the order is split over both and all of it goes."""
    text = "".join(parts[window[0]:window[-1] + 1])
    answer = _safe(labeler, {"text": text, "technique": [], "context": "", "source": source})
    if answer[0] == "benign":
        return {}
    half = len(window) // 2
    found = {} if not half else {**_narrow(labeler, parts, window[:half], source), **_narrow(labeler, parts, window[half:], source)}
    return found or dict.fromkeys(window, answer)


def _windows(parts: list[str], lines: list[int]) -> list[list[int]]:
    """Lines grouped to about WINDOW characters. Neighbours share a line, so an order can't hide in the cut."""
    out, now, size = [], [], 0
    for i in lines:
        if now and size + len(parts[i]) > WINDOW:
            out.append(now)
            now, size = ([now[-1]], len(parts[now[-1]])) if len(parts[now[-1]]) <= OVERLAP else ([], 0)
        now.append(i)
        size += len(parts[i])
    return out + [now] if now else out
