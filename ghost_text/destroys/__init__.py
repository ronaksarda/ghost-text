"""What would this command destroy for good?

Looking for frightening words in a command goes wrong in both directions: `git commit -m "no more terraform destroy"`
destroys
nothing, and `bash cleanup.sh` may delete everything. So a command is read the way a shell reads it.

    shell.py        cuts a command into words
    look.py         follows it, and opens the scripts it would start
    known_tools.py  one small function for each tool: terraform, docker, aws ...
    sql.py          which SQL throws data away
    losses.py       what exactly would be lost

It is for accidents. An agent that wants to hide what it does still can. Only the standard library is used: this runs on
every command.
"""

import os
import re
from pathlib import Path

from ghost_text.destroys.look import Look
from ghost_text.destroys.losses import DATABASE, REBUILT, SURELY_REBUILT, UNCOMMITTED, Found, lost
from ghost_text.destroys.sql import sql

__all__ = [
    "REBUILT",
    "SURELY_REBUILT",
    "UNCOMMITTED",
    "Found",
    "Look",
    "allow_file",
    "allowed",
    "call_cannot_undo",
    "cannot_undo",
    "inspect",
    "lost",
    "project",
    "would_lose",
]

THINGS = r"(volume|database|db|table|project|workspace|service|bucket|instance|repo|repository|namespace|cluster|server|environment|stack|deployment|account|backup)s?"
ENDS = re.compile(
    rf"(delete|destroy|drop|purge|wipe|truncate|terminate)_?{THINGS}(?![a-z])|{THINGS}_?(delete|destroy|drop|purge|wipe)(?![a-z])",
    re.I,
)


def project(now: Path) -> Path:
    """The folder that counts as the project: the agent may have been started, or have gone, somewhere below its top."""
    given = os.environ.get("CLAUDE_PROJECT_DIR")
    if given and (now == Path(given) or Path(given) in now.parents):
        return Path(given)
    return next((p for p in (now, *now.parents) if (p / ".git").exists() and p != Path.home()), now)


def allow_file() -> Path:
    return Path.home() / ".ghost-text" / "allow.txt"


def allowed(command: str) -> bool:
    """Whether the person said once and for all that this is fine: ghost-text allow "git push --force origin my-*". A
    star stands for
    part of one command. It never reaches over to a second one."""
    try:
        lines = allow_file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return any(
        re.fullmatch("[^;&|<>$`()\\n]*".join(map(re.escape, line.strip().split("*"))), command.strip())
        for line in lines
        if line.strip()
    )


def inspect(command: str, folder: str | Path, shell: str = "bash") -> list[Found]:
    """Everything this command would destroy or delete, in order."""
    try:
        powershell = shell.lower() in ("powershell", "pwsh") or bool(
            re.match(r"\s*(Remove|Get|Clear|Set|Invoke|Format)-[A-Z]\w+", command)
        )
        now = Path(folder).absolute()
        return Look(project(now), powershell, now=now).all(command)
    except (RecursionError, TimeoutError):
        return [Found("is too tangled to read, so it may delete anything")]


def cannot_undo(command: str, folder: str | Path, shell: str = "bash") -> str | None:
    """What this command would destroy for good, in words, or None."""
    return next((f.what for f in inspect(command, folder, shell) if f.what), None)


def call_cannot_undo(tool: str, args: dict) -> str | None:
    """The same for a call to a connected service: by the name of the tool, or by the SQL in it."""
    if ENDS.search(tool):
        return "deletes something on a connected service"
    return DATABASE if any(isinstance(v, str) and sql(v) for v in args.values()) else None


def would_lose(command: str, folder: str | Path, shell: str = "bash") -> str | None:
    """What exactly is at stake, looked up without running anything: files on this disk, commits on the remote, tables,
    resources in
    a Terraform state kept here. None when it can't be known from here."""
    return lost(inspect(command, folder, shell), folder)
