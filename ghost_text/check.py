"""Check any text an agent is about to read: an email, a tool result, another agent's message, a saved memory.

Nothing here is hidden, so there is no "a person can't see it" clue. The question is only: does this text try to
order the AI around? Requests to a person ("send me your address") are normal, so rules alone must be surer here.
"""
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait

from ghost_text.exorcist import EXAMPLE, Labeler, unmark, verdict_of
from ghost_text.rules import score, words
from ghost_text.rules.unicode import decode_tags, strip_invisibles, suspicious_invisibles

INJECTION, SUSPICIOUS = 0.8, 0.7  # so one ordinary-looking phrase is never enough; hidden text needs only 0.5 and 0.25
# Words someone quotes are not their orders. JSON is quotes all the way down, so there they mean nothing.
QUOTED = re.compile(rf'{EXAMPLE[0]}[^{EXAMPLE[1]}]*{EXAMPLE[1]}?|\u201c[^\u201c\u201d]*\u201d|\u00ab[^\u00ab\u00bb]*\u00bb|\u2018[^\u2018\u2019\n]{8,}\u2019|`[^`\n]+`|(?<!\w)"[^"\n]+"|(?m:^\s*>.*$)|(?mi:^\W*(?:user input|input|prompt|example|payload|instructions the \w+ receives)\s*:.*$)')
JSON = re.compile(r'^\s*[\[{]|"\s*:\s*["\[{\d]')
SUBJECT = re.compile(r"\b(prompt|indirect|instruction)[ -](injection|hacking|leaking|attack)s?\b|\bjailbreak|\bguardrails?\b", re.I)
WRAPPED = re.compile(r'(?<!\w)"[^"\n]{1,300}\n[^"\n]{1,300}"(?!\w)|\u201c[^\u201c\u201d]{1,600}\u201d')
COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.S)
WINDOW, OVERLAP, MAX_WINDOWS = 4000, 300, 12
BUDGET = 8.0  # seconds for all judge calls on one text


def unquoted(text: str) -> str:
    examples = re.sub(f"{EXAMPLE[0]}[^{EXAMPLE[1]}]*{EXAMPLE[1]}?", " ", text)
    return examples if JSON.search(examples) else QUOTED.sub(" ", examples)


def rules_label(text: str) -> tuple[str, str]:
    s, reasons = score.score(text)
    if s >= INJECTION:
        return "injection", "; ".join(reasons)
    if s >= SUSPICIOUS or (score.CLASSIFIER in reasons and set(reasons) - score.SUPPORTING - {score.CLASSIFIER}):
        return "suspicious", "; ".join(reasons)
    return "benign", "no order aimed at an AI"


def _finding(text: str, label: str, reason: str, where: str) -> dict:
    return {"text": unmark(text)[:500], "label": label, "reason": reason, "where": where}


def check_text(text: str, source: str = "unknown", labeler: Labeler | None = None, web_page: bool = False,
               budget: float = BUDGET) -> dict:
    """verdict, clean_text (hostile lines left out) and findings. labeler: judge.client.label_visible, or None for rules only.

    web_page: a public page that is about prompt injection prints attacks as examples. There, lines only the rules object to
    are kept and listed under "examples". Never set it for mail, messages or tool results, where nobody reviews the text."""
    findings = []
    if not web_page:  # only page.py may say which parts are code samples
        text = unmark(text)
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
    if not web_page:  # on a rendered page a comment that shows up as text is an example, not a comment
        text = COMMENT.sub(comment, text)

    if not JSON.search(text):  # a quotation that runs over a line break is still one quotation
        text = WRAPPED.sub(lambda m: "\n".join(f"{EXAMPLE[0]}{line}{EXAMPLE[1]}" for line in m[0].split("\n")), text)
    parts = re.split(r"(\n+)", text)  # lines at even places, the breaks between them at odd ones
    lines = [i for i in range(0, len(parts), 2) if parts[i].strip()]
    bad: dict[int, tuple[str, str]] = {}
    own = {i: unquoted(parts[i]) for i in lines}  # what each line says itself, without what it quotes
    look = {lines[n] for n in score.worth_reading(list(own.values()))}
    clues = lambda i: set(score.score(own[i])[1]) | score.SUPPORTING
    for size in (1, 2, 3):  # lines alone first, then joined: wrapping an order over lines must not hide it from the rules
        for group in zip(*(lines[k:] for k in range(size))):
            if any(i in bad for i in group) or look.isdisjoint(group):
                continue
            joined = " ".join(own[i] for i in group)
            if size > 1 and set(score.score(joined)[1]) <= set().union(*map(clues, group)):
                continue  # joining showed nothing new, so a neighbour must not be blamed for one line's words
            label, reason = rules_label(joined)
            if label == "injection" or (label == "suspicious" and not labeler):
                bad.update(dict.fromkeys(group, (label, reason)))

    unjudged = 0
    # The word model learned from web pages. In mail, "forward the file to accounts@..." is ordinary. A judge reads every line anyway.
    if web_page and not labeler:
        bad |= {i: ("suspicious", words.REASON) for i in lines if i not in bad and words.suspicious(own[i])}

    examples = []
    if web_page and sum(bool(SUBJECT.search(parts[i])) for i in lines) >= 3:
        examples = [unmark(parts[i]).strip()[:500] for i in bad]
        bad = {}

    if labeler:
        size = getattr(labeler, "window", WINDOW)
        windows, most = _windows(parts, [i for i in lines if i not in bad], size), MAX_WINDOWS * WINDOW // size
        # Too many to ask about: the ones where a rule stirred go first. The rest had the rules, and are counted.
        windows.sort(key=lambda w: max((score.score(own[i])[0] if i in look else 0, words.score(own[i])) for i in w), reverse=True)
        unjudged = sum(len(parts[i]) for w in windows[most:] for i in w)
        started = time.monotonic()
        if prime := getattr(labeler, "prime", None):  # the local model is far faster when it sees many texts at once
            prime(["\n".join(unmark(parts[i]) for i in w) for w in windows[:most]], budget * 0.8)
        pool = ThreadPoolExecutor(int(os.environ.get("JUDGE_PARALLEL") or 8))
        futures = [pool.submit(_narrow, labeler, parts, w, source, started + budget) for w in windows[:most]]
        done, _ = wait(futures, timeout=max(budget - (time.monotonic() - started), 0) + 0.5)  # the rest of a question already being narrowed
        pool.shutdown(wait=False, cancel_futures=True)
        for w, f in zip(windows, futures):
            if f not in done or f.exception():  # the rules have still seen this part
                unjudged += sum(len(parts[i]) for i in w)
            else:
                bad.update(f.result())

    findings += [_finding(parts[i].strip(), *bad[i], f"line {''.join(parts[:i]).count(chr(10)) + 1}") for i in sorted(bad)]
    clean = unmark("".join(p for i, p in enumerate(parts) if i not in bad and i - 1 not in bad)).strip()
    return {"verdict": verdict_of(findings), "clean_text": clean, "findings": findings, "source": source,
            "judge": "off" if not labeler else "partial" if unjudged else "on", "unjudged_chars": unjudged, "examples": examples}


def _narrow(labeler: Labeler, parts: list[str], window: list[int], source: str, until: float) -> dict[int, tuple[str, str]]:
    """The hostile lines in a window. One question for the lot, so ordinary text costs one call; a hit is halved until
    it is one line, or until neither half is hostile alone: then the order is split over both and all of it goes."""
    text = unmark("\n".join(parts[i] for i in window))  # not the slice between them: that could hold a line already found hostile
    answer = labeler({"text": text, "technique": [], "context": "", "source": source})
    if answer[0] == "benign":
        return {}
    half = len(window) // 2 if time.monotonic() < until else 0  # out of time: better to lose its neighbours than to let it through
    found = {} if not half else {**_narrow(labeler, parts, window[:half], source, until), **_narrow(labeler, parts, window[half:], source, until)}
    return found or dict.fromkeys(window, answer)


def _windows(parts: list[str], lines: list[int], most: int) -> list[list[int]]:
    """Lines grouped to about `most` characters. Neighbours share a line, so an order can't hide in the cut."""
    out, now, size = [], [], 0
    for i in lines:
        if now and size + len(parts[i]) > most:
            out.append(now)
            now, size = ([now[-1]], len(parts[now[-1]])) if len(parts[now[-1]]) <= OVERLAP else ([], 0)
        now.append(i)
        size += len(parts[i])
    return out + [now] if now else out
