"""Read a web page safely: hidden text judged and removed, then the visible text checked too."""
import time

from ghost_text.check import check_text
from ghost_text.exorcist import BUDGET, exorcise, rules_labeler
from ghost_text.judge import client as judge
from ghost_text.scanner.scan import scan

RANK = ("clean", "uneasy", "haunted")


def visible_labeler():
    """The judge for text in plain sight, or None for rules only."""
    return judge.label_visible if judge.configured() and judge.alive() else None


def finish(scanned: dict, source: str, judge_visible: bool = True) -> dict:
    """Judge a scan() result, hidden and visible text both. verdict is the worse of the two.

    judge_visible=False keeps the page's ordinary text away from the model and checks it with rules only."""
    visible, started = visible_labeler(), time.monotonic()
    page = exorcise(scanned, judge.label if visible else rules_labeler)
    left = max(BUDGET - (time.monotonic() - started), 1.0)
    seen = check_text(page.pop("marked_text"), source, visible if judge_visible else None, web_page=True, budget=left)
    state = "offline" if not visible else "partial" if page["unjudged"] or seen["unjudged_chars"] else "online"
    return {**page, "verdict": max(page["verdict"], seen["verdict"], key=RANK.index), "clean_text": seen["clean_text"],
            "visible": seen["findings"], "examples": seen["examples"], "judge": state, "judge_ms": round((time.monotonic() - started) * 1000)}


def read_page(url: str | None = None, html: str | None = None, **options) -> dict:
    return finish(scan(url=url, html=html, **options), url or "pasted HTML")
