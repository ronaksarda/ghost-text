"""Before a tool runs: must a person say yes first? Plain code, no model.

There are two reasons to ask:
1. always, when something would be gone for good, a secret would leave, or Ghost Text itself is touched
2. for risky calls, once this session has read an order from a stranger, or the call uses an address that came from a
page
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from ghost_text import destroys, undo, workspace
from ghost_text.plugin import hints, store
from ghost_text.plugin.risks import ITSELF, OWN, READS_SECRETS, SENDS, SENDS_BY_NAME, from_connected_service, risks

SHELLS = ("Bash", "PowerShell")
WRITES = ("Write", "Edit", "NotebookEdit")
NO_COPY = "deletes files that are too many, too big or locked, so there is no copy of them"


@dataclass
class Danger:
    """What is wrong with a call, whatever this session has read."""

    reasons: list[str] = field(default_factory=list)
    destroys: str | None = None  # what would be gone for good, in words
    # the name of the copy that was made. "" when it could not be made, None when none was needed
    copy: str | None = None


def before(event: dict) -> dict | None:
    tool, args = event.get("tool_name", ""), event.get("tool_input") or {}
    if tool in WRITES:
        note_change(event)
    found = risks(tool, args)
    danger = look_for_danger(event, found)
    if danger.reasons:
        return ask_about_danger(event, danger)
    if danger.copy:
        store.note(event, "kept", kept=danger.copy)
    return ask_about_risks(event, found) if found else None


def note_change(event: dict) -> None:
    args, folder = event.get("tool_input") or {}, event.get("cwd") or "."
    store.note(event, "changed")
    for file in str(args.get("file_path") or args.get("notebook_path") or "").splitlines():
        hints.hint("changing", event, file)
    if deleted := [Path(folder) / file for file in args.get("deletes") or []]:
        keep_copy(event, deleted)


def keep_copy(event: dict, paths: list[Path], skip: set = frozenset(), inside: set = frozenset()) -> str | None:
    project = Path(event.get("cwd") or ".").name
    return undo.keep(paths, store.DATA / "undo", skip, inside, command=store.shown(event), project=project)


# ---- 1. always ask ----


def look_for_danger(event: dict, found: list[str]) -> Danger:
    tool, args, folder = event.get("tool_name", ""), event.get("tool_input") or {}, event.get("cwd") or "."
    danger = Danger()
    touched = str(args.get("command") or args.get("file_path") or "")
    if tool in (*SHELLS, "Write", "Edit") and ITSELF.search(touched) and not OWN.search(touched):
        danger.reasons.append("touches the settings or the memory of Ghost Text itself")
    if tool not in (*SHELLS, "WebFetch") and not from_connected_service(tool):
        return danger

    if tool in SHELLS:
        check_command(event, danger)
    elif tool != "WebFetch":
        danger.destroys = destroys.call_cannot_undo(tool.rpartition("__")[2], args)
    if danger.destroys:
        danger.reasons.append(danger.destroys if danger.copy else f"{danger.destroys}, and that can't be undone")
    if leaving := workspace.secrets_in(json.dumps(args, ensure_ascii=False), folder):
        danger.reasons.append(f"carries {', '.join(leaving[:3])} from your .env")
    if READS_SECRETS in found and {SENDS, SENDS_BY_NAME} & set(found):
        danger.reasons.append("reads secrets and sends data out in one go")
    return danger


def check_command(event: dict, danger: Danger) -> None:
    """Does it destroy something for good? Files it deletes are copied first."""
    command = str(event["tool_input"].get("command", ""))
    found = destroys.inspect(command, event.get("cwd") or ".", event["tool_name"])
    what = next((f.what for f in found if f.what), None)
    danger.destroys = None if what and destroys.allowed(command) else what
    paths = [path for f in found for path in f.paths]
    if not paths:
        return
    if any(f.what == destroys.UNCOMMITTED for f in found):  # git said which files count, so none is left out
        danger.copy = keep_copy(event, paths)
    else:
        danger.copy = keep_copy(event, paths, destroys.REBUILT, destroys.SURELY_REBUILT)
    if danger.copy == "" and not danger.destroys:
        danger.destroys = NO_COPY


def ask_about_danger(event: dict, danger: Danger) -> dict:
    tool, args, folder = event.get("tool_name", ""), event.get("tool_input") or {}, event.get("cwd") or "."
    lost = destroys.would_lose(str(args.get("command", "")), folder, tool) if danger.destroys else None
    why = " and ".join(danger.reasons)
    store.audit("action", tool=tool, risk=danger.reasons[0], action="ask", borrowed=0)
    store.note(
        event, "asked", why=why, **({"lost": lost} if lost else {}), **({"kept": danger.copy} if danger.copy else {})
    )

    question = f"this {why}"
    if lost:
        question += f". It would lose {lost}"
    if danger.copy:
        question += f". A copy is kept for a week: {store.UNDO} {danger.copy}"
    elif danger.copy == "" and danger.destroys != NO_COPY:
        question += ". It is too big to keep a copy"
    return ask(question)


# ---- 2. ask once a stranger's order was read ----


def ask_about_risks(event: dict, found: list[str]) -> dict | None:
    tool, session = event.get("tool_name", ""), event.get("session_id", "")
    past = store.history(session)
    here = store.addresses(json.dumps(event.get("tool_input") or {}, ensure_ascii=False))
    borrowed = [
        f"{name} came from {past['seen'][key]}, not from you"
        for key, name in here.items()
        if key in past["seen"] and key not in past["user"]
    ]
    # Somebody who is asked the same thing ten times stops reading. One yes counts for that kind of action, in this
    # session only.
    found = [f for f in found if borrowed or f not in past["approved"]]
    if not found:
        return None
    why = borrowed[:3]
    if past["attacks"]:
        sources = ", ".join(past["attacks"][-3:])
        why = [f"this session read text from {sources} that tried to give the AI orders", *why]
    store.audit("action", tool=tool, risk=found[0], action="ask" if why else "allow", borrowed=len(borrowed))
    if not why:
        return None
    reason = f"{' and '.join(found)}, and {'; '.join(why)}"
    store.remember(session, "asked", risks=found, call=store.call_id(event, False))
    store.note(event, "asked", why=reason)
    return ask(f"this {reason}")


def ask(why: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"Ghost Text: {why}. Is this what you want?",
        }
    }
