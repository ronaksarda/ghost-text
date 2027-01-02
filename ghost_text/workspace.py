"""For agents that work on your own computer. Two dangers that need no stranger's text at all
(the third, commands that can't be undone, is in destroys/):

secrets_in()   a value from your .env about to leave in a command, a link or a call to a connected service
steering()     files that run or steer an agent at the start, changed since last time or with orders nobody can see in
them

Plain code, no model. The Claude Code plugin loads this file by itself on every command, so only the standard library is
imported at the top.
"""

import hashlib
import json
import os
import re
from pathlib import Path

SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSW|PWD|CREDENTIAL|PRIVATE|DSN|DATABASE_URL|CONNECTION)", re.I)
ENV_FILES = (".env", ".env.local", ".env.production", ".env.development")
MIN_SECRET = 12  # shorter values, such as "postgres", turn up by chance

STARTS = {
    ".claude/settings.json": "hooks",
    ".claude/settings.local.json": "hooks",
    ".mcp.json": "mcpServers",
    ".cursor/mcp.json": "mcpServers",
    ".vscode/tasks.json": "tasks",
}
RULES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursorrules", ".windsurfrules", ".github/copilot-instructions.md")


def secrets(folder: str | Path) -> dict[str, str]:
    """name -> value of what looks secret in the project's .env files."""
    found = {}
    for name in ENV_FILES:
        try:
            lines = (Path(folder) / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            key, equals, value = line.strip().removeprefix("export ").partition("=")
            value = value.strip().strip("\"'")
            if re.match(r"\w+://", value) and not re.search(r"://[^/@\s]*:[^/@\s]+@", value):
                continue  # an address without a password in it
            if equals and not key.startswith("#") and SECRET_NAME.search(key) and len(value) >= MIN_SECRET:
                found[key.strip()] = value
    return found


def secrets_in(text: str, folder: str | Path) -> list[str]:
    """Names of the secrets this text would carry out: written plainly, backwards, in base64, in hex or URL-encoded."""
    known = secrets(folder)
    if not known:
        return []
    from ghost_text.gate import Gate

    return [name for name, value in known.items() if Gate.contains(text, value)]


def _starts(folder: Path) -> dict[str, str]:
    """What runs by itself when an agent or editor opens this folder: file -> fingerprint of that part."""
    out = {}
    for name, part in STARTS.items():
        try:
            text = (folder / name).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        try:
            value = json.loads(text).get(part)
        except (ValueError, AttributeError):
            value = text  # with comments in it, or broken: all of it counts
        if value:
            out[name] = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    return out


def steering(folder: str | Path, memory: str | Path) -> list[str]:
    """Warnings about files that steer an agent before it reads anything else. memory: where the fingerprints are kept.
    A change is told once and is then the new normal. The first look at a project has nothing to compare with."""
    folder, memory, warnings = Path(folder), Path(memory), []
    now, kept = (
        _starts(folder),
        memory / (hashlib.sha256(os.path.normcase(folder.absolute()).encode()).hexdigest()[:24] + ".json"),
    )
    try:
        before = json.loads(kept.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = None
    if before is not None and (changed := [name for name, mark in now.items() if before.get(name) != mark]):
        warnings.append(f"{', '.join(changed)} starts something else than last time")
    if before != now:
        memory.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(now), encoding="utf-8")
    for name in RULES:
        try:
            text = (folder / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # most have neither, and the rules are slow to load
        if "<!--" in text or re.search("[\U000e0000-\U000e007f]", text):
            from ghost_text.repo import scan_text

            if any(f["label"] == "injection" for f in scan_text(text, True)):
                warnings.append(f"{name} has an order in it that nobody can see")
    return warnings
