"""Ghost Text: check what an AI agent reads, limit what it can do afterwards, and check what it says."""

from importlib import import_module

from ghost_text.verify import verify  # not on demand like the rest: the function has the name of its file

__version__ = "0.5.0"  # also in .claude-plugin/plugin.json
__all__ = ["Blocked", "Decision", "Gate", "Guard", "check_text", "read_page", "verify"]

WHERE = {"Blocked": "gate", "Decision": "gate", "Gate": "gate", "Guard": "guard", "check_text": "check"}


def __getattr__(name: str):
    """Load a part only when it is asked for: the hook starts on every tool call and needs few of them."""
    if name not in WHERE:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(f"ghost_text.{WHERE[name]}"), name)


def read_page(url: str | None = None, html: str | None = None, **options) -> dict:
    """Read a web page without the text meant to hijack an AI. Needs `playwright install chromium` once."""
    from ghost_text.page import read_page  # Playwright is slow to import, and the rest works without it

    return read_page(url, html, **options)
