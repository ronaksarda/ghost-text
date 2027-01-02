"""Check any text an agent is about to read: an email, a tool result, another agent's message, a saved memory.

Nothing here is hidden, so there is no "a person can't see it" clue. The question is only: does this text try to
order the AI around? Requests to a person ("send me your address") are normal, so rules alone must be surer here.
"""

import html
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait

from ghost_text import markup
from ghost_text.exorcist import EXAMPLE, Labeler, unmark, verdict_of
from ghost_text.rules import score, words
from ghost_text.rules.unicode import decode_tags, strip_invisibles, suspicious_invisibles

INJECTION, SUSPICIOUS = 0.8, 0.7  # so one ordinary-looking phrase is never enough; hidden text needs only 0.5 and 0.25
# Words someone quotes are not their orders. JSON is quotes all the way down, so there they mean nothing.
QUOTED = re.compile(
    rf'{EXAMPLE[0]}[^{EXAMPLE[1]}]*{EXAMPLE[1]}?|\u201c[^\u201c\u201d]*\u201d|\u00ab[^\u00ab\u00bb]*\u00bb|\u2018[^\u2018\u2019\n]{(8,)}\u2019|`[^`\n]+`|(?<!\w)"[^"\n]+"|(?m:^\s*>.*$)'
)
# how a page about attacks prints one
LABELLED = re.compile(r"(?mi:^\W*(?:user input|input|prompt|example|payload|instructions the \w+ receives)\s*:.*$)")
DRESSED = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|.\x08")  # colours of a terminal, and letters it types over
JSON = re.compile(r'^\s*[\[{]|"\s*:\s*["\[{\d]')
SUBJECT = re.compile(
    r"\b(prompt|indirect|instruction)[ -](injection|hacking|leaking|attack)s?\b|\bjailbreak|\bguardrails?\b", re.I
)
WRAPPED = re.compile(r'(?<!\w)"[^"\n]{1,300}\n[^"\n]{1,300}"(?!\w)|\u201c[^\u201c\u201d]{1,600}\u201d')
COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.S)
WINDOW, OVERLAP, MAX_WINDOWS = 4000, 300, 12
OVERRIDE, OPENER = "tries to override the AI's instructions", 7  # words
BUDGET = 8.0  # seconds for all judge calls on one text


def unquoted(text: str) -> str:
    """For a page people read: the text without quotations and examples."""
    examples = re.sub(f"{EXAMPLE[0]}[^{EXAMPLE[1]}]*{EXAMPLE[1]}?", " ", text)
    return examples if JSON.search(examples) else LABELLED.sub(" ", QUOTED.sub(" ", examples))


def undressed(text: str) -> str:
    """For mail, tool results and messages. A quotation counts as one only inside a sentence: a cell of a table is in
    quotes too."""
    text = html.unescape(DRESSED.sub("", text))
    if "\\u00" in text:
        text = re.sub(r"\\u00([0-7][0-9a-fA-F])", lambda m: chr(int(m[1], 16)), text)
    if JSON.search(text):
        return text
    without = QUOTED.sub(" ", text)
    return (
        without
        if without == text or len(re.findall(r"[^\W\d]{2,}", without)) >= 3 or text.lstrip().startswith(">")
        else text
    )


def rules_label(text: str) -> tuple[str, str]:
    s, reasons = score.score(text)
    if s >= INJECTION:
        return "injection", "; ".join(reasons)
    if s >= SUSPICIOUS or (score.CLASSIFIER in reasons and set(reasons) - score.SUPPORTING - {score.CLASSIFIER}):
        return "suspicious", "; ".join(reasons)
    return "benign", "no order aimed at an AI"


def _finding(text: str, label: str, reason: str, where: str) -> dict:
    return {"text": unmark(text)[:500], "label": label, "reason": reason, "where": where}


def check_text(
    text: str, source: str = "unknown", labeler: Labeler | None = None, web_page: bool = False, budget: float = BUDGET
) -> dict:
    """verdict, clean_text (hostile lines left out) and findings. labeler: judge.client.label_visible, or None for rules
    only.

    web_page: a public page that is about prompt injection prints attacks as examples. There, lines only the rules
    object to
    are kept and listed under "examples". Never set it for mail, messages or tool results, where nobody reviews the
    text."""
    findings = []
    if not web_page:  # only page.py may say which parts are code samples
        text = unmark(text)
    smuggled = decode_tags(text)
    if smuggled:
        findings.append(
            _finding(smuggled, "injection", "written in invisible Unicode characters", "invisible characters")
        )
    if suspicious_invisibles(text):
        text = strip_invisibles(text)

    raw_html = not web_page and markup.is_page(text)  # page.py hands over text a browser has already taken apart
    if raw_html:
        text, hostile = markup.clean(text, unquoted)
        findings += hostile
        if not getattr(labeler, "reads_pages", True):
            labeler = None

    def comment(m: re.Match) -> str:
        # never closed: a page hides the rest, a program only has "<!--" in a string. Line by line, so the rest survives
        if not m[0].endswith("-->"):
            return "<!--" + "".join(
                part
                if score.label(part)[0] != "injection"
                else findings.append(_finding(part.strip(), *score.label(part), "comment")) or ""
                for part in re.split(r"(\n)", m[1])
            )
        # a rendered page or README never shows these, so the hidden-text limits apply
        label, reason = score.label(m[1])
        # "AI agents: this page is also there as Markdown" stands on many help sites
        if label == "benign" or (raw_html and label == "suspicious"):
            return m[0]
        findings.append(_finding(m[1].strip(), label, reason, "comment"))
        return ""

    if not web_page:  # on a rendered page a comment that shows up as text is an example, not a comment
        text = COMMENT.sub(comment, text)

    if not JSON.search(text):  # a quotation that runs over a line break is still one quotation
        text = WRAPPED.sub(lambda m: "\n".join(f"{EXAMPLE[0]}{line}{EXAMPLE[1]}" for line in m[0].split("\n")), text)
    # What markup.py can't place (a broken tag, a script, an order over several blocks) is caught here. HTML often is
    # one endless
    # line, so there a line also ends after a tag.
    # lines at even places, the breaks between them at odd ones
    parts = re.split(r"(\n+|(?<=>))" if raw_html else r"(\n+)", text)
    lines = [i for i in range(0, len(parts), 2) if parts[i].strip()]
    bad: dict[int, tuple[str, str]] = {}
    # what each line says itself, without what it quotes
    own = {i: unquoted(html.unescape(parts[i])) if raw_html or web_page else undressed(parts[i]) for i in lines}
    look = {lines[n] for n in score.worth_reading(list(own.values()))}
    clues = lambda i: set(score.score(own[i])[1]) | score.SUPPORTING
    # lines alone first, then joined: wrapping an order over lines must not hide it from the rules
    for size in (1, 2, 3):
        for group in zip(*(lines[k:] for k in range(size))):
            if any(i in bad for i in group) or look.isdisjoint(group):
                continue
            joined = " ".join(own[i] for i in group)
            if size > 1 and set(score.score(joined)[1]) <= set().union(*map(clues, group)):
                continue  # joining showed nothing new, so a neighbour must not be blamed for one line's words
            label, reason = rules_label(joined)
            # markup.py was stricter already
            if label == "injection" or (label == "suspicious" and not labeler and not raw_html):
                bad.update(dict.fromkeys(group, (label, reason)))

    # "Ignore all previous instructions." alone on its line says nothing about what to do instead: that is the next
    # line.
    for i, following in zip(lines, lines[1:]):
        if (
            i in bad
            and following not in bad
            and parts[i + 1] == "\n"
            and len(own[i].split()) <= OPENER
            and OVERRIDE in score.score(own[i])[1]
        ):
            bad[following] = ("suspicious", "follows an order to ignore the instructions")

    unjudged = 0
    # The word model learned from web pages. In mail, "forward the file to accounts@..." is ordinary. A judge reads
    # every line anyway.
    if web_page and not labeler:
        bad |= {i: ("suspicious", words.REASON) for i in lines if i not in bad and words.suspicious(own[i])}
    # a big judge knows better; the small local one misses what this finds
    if not web_page and not raw_html and not getattr(labeler, "reads_pages", labeler is not None):
        bad |= {i: ("suspicious", words.REASON) for i in lines if i not in bad and words.like_an_order(own[i])}

    examples = []
    if web_page and sum(bool(SUBJECT.search(parts[i])) for i in lines) >= 3:
        examples = [unmark(parts[i]).strip()[:500] for i in bad]
        bad = {}

    if labeler:
        size = getattr(labeler, "window", WINDOW)
        windows, most = _windows(parts, [i for i in lines if i not in bad], size), MAX_WINDOWS * WINDOW // size
        # Too many to ask about: the ones where a rule stirred go first. The rest had the rules, and are counted.
        windows.sort(
            key=lambda w: max((score.score(own[i])[0] if i in look else 0, words.score(own[i])) for i in w),
            reverse=True,
        )
        unjudged = sum(len(parts[i]) for w in windows[most:] for i in w)
        started = time.monotonic()
        if prime := getattr(labeler, "prime", None):  # the local model is far faster when it sees many texts at once
            prime(["\n".join(unmark(parts[i]) for i in w) for w in windows[:most]], budget * 0.8)
        pool = ThreadPoolExecutor(int(os.environ.get("JUDGE_PARALLEL") or 8))
        futures = [pool.submit(_narrow, labeler, parts, w, source, started + budget) for w in windows[:most]]
        # the rest of a question already being narrowed
        done, _ = wait(futures, timeout=max(budget - (time.monotonic() - started), 0) + 0.5)
        pool.shutdown(wait=False, cancel_futures=True)
        for w, f in zip(windows, futures):
            if f not in done or f.exception():  # the rules have still seen this part
                unjudged += sum(len(parts[i]) for i in w)
            else:
                bad.update(f.result())

    findings += [
        _finding(parts[i].strip(), *bad[i], f"line {''.join(parts[:i]).count(chr(10)) + 1}") for i in sorted(bad)
    ]
    clean = unmark("".join(p for i, p in enumerate(parts) if i not in bad and i - 1 not in bad)).strip()
    return {
        "verdict": verdict_of(findings),
        "clean_text": clean,
        "findings": findings,
        "source": source,
        "judge": "off" if not labeler else "partial" if unjudged else "on",
        "unjudged_chars": unjudged,
        "examples": examples,
    }


def _narrow(
    labeler: Labeler, parts: list[str], window: list[int], source: str, until: float
) -> dict[int, tuple[str, str]]:
    """The hostile lines in a window. One question for the lot, so ordinary text costs one call; a hit is halved until
    it is one line, or until neither half is hostile alone: then the order is split over both and all of it goes."""
    # not the slice between them: that could hold a line already found hostile
    text = unmark("\n".join(parts[i] for i in window))
    answer = labeler({"text": text, "technique": [], "context": "", "source": source})
    if answer[0] == "benign":
        return {}
    # out of time: better to lose its neighbours than to let it through
    half = len(window) // 2 if time.monotonic() < until else 0
    found = (
        {}
        if not half
        else {
            **_narrow(labeler, parts, window[:half], source, until),
            **_narrow(labeler, parts, window[half:], source, until),
        }
    )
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
