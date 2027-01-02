"""One event in, one answer out. Every event of the agent comes through here.

If anything breaks, the tool call goes on as if this were not installed. What went wrong is in errors.log.
"""

import json
import shutil
import sys
import time

from ghost_text import workspace
from ghost_text.plugin import asking, cleaning, helper, hints, store


def session_start(event: dict) -> dict | None:
    folder = store.DATA / "sessions"
    for old in folder.iterdir() if folder.exists() else ():
        if time.time() - old.stat().st_mtime > 7 * 86400:
            shutil.rmtree(old, ignore_errors=True)
    state = helper.running()
    try:
        alive = state and helper.talk(state, {"texts": [], "source": "", "stranger": False}) == []
    except Exception:
        alive = False
    if not alive:
        helper.start_helper()
    warnings = workspace.steering(event.get("cwd") or ".", store.DATA / "projects")
    if not warnings:
        return None
    store.remember(event.get("session_id", ""), "attack", source="this project's settings", count=len(warnings))
    return {
        "systemMessage": f"Ghost Text: {'; '.join(warnings)}. If that wasn't you, look at it before you go on. Risky commands ask first in this session."
    }


def prompt(event: dict) -> None:
    text = str(event.get("prompt", ""))
    # not typed by a person
    if not text.lstrip().startswith(("<task-notification", "<agent-message", "<cross-session", "<channel")):
        if targets := list(store.addresses(text)):
            store.remember(event.get("session_id", ""), "user", targets=targets)


def handle(event: dict) -> dict | None:
    do = {
        "PreToolUse": asking.before,
        "PostToolUse": cleaning.after,
        "PostToolUseFailure": cleaning.failed,
        "UserPromptSubmit": prompt,
        "SessionStart": session_start,
        "Stop": hints.stop,
    }.get(event.get("hook_event_name"))
    return do(event) if do else None


def main(argv: list[str]) -> int:
    from ghost_text.plugin import other_agents  # it needs this file too

    if argv and argv[0] in ("serve", "setup"):
        {"serve": helper.serve, "setup": helper.setup}[argv[0]]()
        return 0
    if argv and argv[0] == "show":
        from ghost_text.cli import main as cli

        return cli(["show", str(store.DATA / "timeline.jsonl")])
    if argv and argv[0] == "undo":
        from ghost_text.cli import main as cli

        return cli(["undo", *argv[1:2], "--store", str(store.DATA / "undo")])
    if argv and argv[0] == "report":
        from ghost_text.cli import main as cli

        store.DATA.mkdir(parents=True, exist_ok=True)
        (store.DATA / "audit.jsonl").touch()
        return cli(["report", str(store.DATA / "audit.jsonl")])
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        out = other_agents.other_agent(event, argv[1]) if argv[:1] == ["--for"] else handle(event)
    except Exception as e:
        store.write_error(e)
        return 0  # never stand in the way of the tool call
    if out:
        sys.stdout.buffer.write(json.dumps(out).encode())
    return 0
