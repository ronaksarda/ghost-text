"""Read a web page safely: hidden text judged and removed, then the visible text checked too."""
from ghost_text.check import check_text
from ghost_text.exorcist import exorcise, rules_labeler
from ghost_text.judge import client as judge
from ghost_text.scanner.scan import scan

RANK = ("clean", "uneasy", "haunted")


def visible_labeler():
    """The judge for text in plain sight, or None for rules only."""
    return judge.label_visible if judge.configured() and judge.alive() else None


def finish(scanned: dict, source: str) -> dict:
    """Judge a scan() result, hidden and visible text both. verdict is the worse of the two."""
    visible = visible_labeler()
    page = exorcise(scanned, judge.label if visible else rules_labeler)
    seen = check_text(page["clean_text"], source, visible)
    return {**page, "verdict": max(page["verdict"], seen["verdict"], key=RANK.index), "clean_text": seen["clean_text"],
            "visible": seen["findings"], "judge": "online" if visible else "offline"}


def read_page(url: str | None = None, html: str | None = None, **options) -> dict:
    return finish(scan(url=url, html=html, **options), url or "pasted HTML")
