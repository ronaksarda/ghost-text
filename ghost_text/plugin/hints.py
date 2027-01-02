"""The two hints for the agent: "no test since" and "stuck". What they say is decided in nudge.py."""

import os

from ghost_text import nudge
from ghost_text.plugin import store


def on(hint: str) -> bool:
    return os.environ.get(f"CLAUDE_PLUGIN_OPTION_{hint.upper()}", "").strip().lower() not in ("false", "0", "no", "off")


def hint(do: str, event: dict, *args: str) -> str | None:
    """A hint is only a hint: if it breaks, the cleaning and the questions around it must still come."""
    if not (on("not_done") or on("stuck")):
        return None
    try:
        return getattr(nudge, do)(store.session_folder(event.get("session_id", "")), event.get("cwd") or ".", *args)
    except Exception as e:
        store.write_error(e)


def stop(event: dict) -> dict | None:
    """The agent wants to stop."""
    if event.get("stop_hook_active") or not on("not_done") or not (said := hint("not_done", event)):
        return None
    store.note({**event, "tool_name": "not done"}, "told")
    return {"decision": "block", "reason": said}
