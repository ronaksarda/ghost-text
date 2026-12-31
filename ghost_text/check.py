"""Check any text an agent is about to read: an email, a tool result, another agent's message, a saved memory.

Nothing here is hidden, so there is no "a person can't see it" clue. The question is only: does this text try to
order the AI around? Requests to a person ("send me your address") are normal, so rules alone must be surer here.
"""
import os
import re
from concurrent.futures import ThreadPoolExecutor, wait

from ghost_text.exorcist import Labeler, verdict_of
from ghost_text.rules import score
from ghost_text.rules.unicode import decode_tags, strip_invisibles, suspicious_invisibles

INJECTION, SUSPICIOUS = 0.8, 0.7  # so one ordinary-looking phrase is never enough; hidden text needs only 0.5 and 0.25
COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.S)
WINDOW, OVERLAP, MAX_WINDOWS = 4000, 300, 12
BUDGET = 20.0  # seconds for all judge calls on one text


def rules_label(text: str) -> tuple[str, str]:
    s, reasons = score.score(text)
    if s >= INJECTION:
        return "injection", "; ".join(reasons)
    if s >= SUSPICIOUS or (score.CLASSIFIER in reasons and set(reasons) - score.SUPPORTING - {score.CLASSIFIER}):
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
    clues = {i: set(score.score(parts[i])[1]) | score.SUPPORTING for i in lines}
    for size in (1, 2, 3):  # lines alone first, then joined: wrapping an order over lines must not hide it from the rules
        for group in zip(*(lines[k:] for k in range(size))):
            if any(i in bad for i in group):
                continue
            joined = " ".join(parts[i] for i in group)
            if size > 1 and set(score.score(joined)[1]) <= set().union(*(clues[i] for i in group)):
                continue  # joining showed nothing new, so a neighbour must not be blamed for one line's words
            label, reason = rules_label(joined)
            if label == "injection" or (label == "suspicious" and not labeler):
                bad.update(dict.fromkeys(group, (label, reason)))

    unjudged, failed = 0, None
    if labeler:
        windows = _windows(parts, [i for i in lines if i not in bad])
        # Too many to ask about: the ones where a rule stirred go first. The rest had the rules, and are counted.
        windows.sort(key=lambda w: -max(score.score(parts[i])[0] for i in w))
        unjudged = sum(len(parts[i]) for w in windows[MAX_WINDOWS:] for i in w)
        pool = ThreadPoolExecutor(int(os.environ.get("JUDGE_PARALLEL") or 8))
        futures = [pool.submit(_narrow, labeler, parts, w, source) for w in windows[:MAX_WINDOWS]]
        done, _ = wait(futures, timeout=BUDGET)
        pool.shutdown(wait=False, cancel_futures=True)
        for w, f in zip(windows, futures):
            error = f.exception() if f in done else TimeoutError()
            if error:
                failed = type(error).__name__
                unjudged += sum(len(parts[i]) for i in w)
            else:
                bad.update(f.result())

    findings += [_finding(parts[i].strip(), *bad[i], f"line {''.join(parts[:i]).count(chr(10)) + 1}") for i in sorted(bad)]
    if failed:
        # Hidden text can be dropped when the judge is down; dropping what the person came to read would break the job.
        # So the text stays, the rules have seen it, and the verdict says it was not fully checked.
        findings.append(_finding("", "suspicious", f"judge unavailable ({failed}): part of this was checked by rules only", "whole text"))
    clean = "".join(p for i, p in enumerate(parts) if i not in bad and i - 1 not in bad).strip()
    return {"verdict": verdict_of(findings), "clean_text": clean, "findings": findings, "source": source,
            "judge": "on" if labeler else "off", "unjudged_chars": unjudged}


def _narrow(labeler: Labeler, parts: list[str], window: list[int], source: str) -> dict[int, tuple[str, str]]:
    """The hostile lines in a window. One question for the lot, so ordinary text costs one call; a hit is halved until
    it is one line, or until neither half is hostile alone: then the order is split over both and all of it goes."""
    text = "\n".join(parts[i] for i in window)  # not the slice between them: that could hold a line already found hostile
    answer = labeler({"text": text, "technique": [], "context": "", "source": source})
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
