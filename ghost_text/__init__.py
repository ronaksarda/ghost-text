"""Ghost Text: check what an AI agent reads, limit what it can do afterwards, and check what it says."""
from ghost_text.check import check_text
from ghost_text.gate import Blocked, Decision, Gate
from ghost_text.guard import Guard
from ghost_text.verify import verify

__version__ = "0.4.0"  # also in .claude-plugin/plugin.json
__all__ = ["Blocked", "Decision", "Gate", "Guard", "check_text", "read_page", "verify"]


def read_page(url: str | None = None, html: str | None = None, **options) -> dict:
    """Read a web page without the text meant to hijack an AI. Needs `playwright install chromium` once."""
    from ghost_text.page import read_page  # Playwright is slow to import, and the rest works without it
    return read_page(url, html, **options)
