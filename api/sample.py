"""Answers for the command box on the website. A visitor's command is read against a small made-up project, never
against this server:
every place where the reader would look at the disk, at git or at the environment is answered from here."""

from pathlib import Path

from ghost_text.destroys import Look, lost

FILES = {
    "cleanup.sh": "#!/bin/sh\nrm -rf ~/work\n",
    "tidy.sh": "#!/bin/sh\nrm -rf build dist\n",
    "reset.sql": "DROP TABLE users;\n",
    "package.json": '{"scripts": {"build": "rm -rf dist && tsc", "reset": "rm -rf ~/work"}}',
    "Makefile": "clean:\n\trm -rf build\n\nwipe:\n\tterraform destroy\n",
}
HOME = Path("/srv/sample/shop")


class Sample(Look):
    def file(self, name: str, mine: bool = False) -> str | None:
        return FILES.get(name.removeprefix("./")) if self.place == "here" or mine else None

    def real(self, target, path, kind):
        return []

    def variable(self, name):
        return ""

    def holds(self, path):
        return False

    def exists(self, path):
        return path.name in FILES or path.suffix != ""

    def changed(self, where, kind, ignored, only):
        return [Path("src/app.py")]

    def resources(self, folder):
        return ["aws_db_instance.customers", "aws_s3_bucket.backups", "aws_instance.shop"]


def answer(command: str) -> dict:
    """{"held": bool, "why": ..., "lost": ...}"""
    try:
        found = Sample(HOME).all(command)
    except (RecursionError, TimeoutError):
        return {"held": True, "why": "is too tangled to read, so it may delete anything", "lost": None}
    held = [f for f in found if f.what]
    for f in held:
        f.paths = []  # made up: there is nothing to measure
    names = lost([f for f in held if f.names and f.names != ["push"]], HOME) if held else None
    return {"held": bool(held), "why": held[0].what if held else None, "lost": names}
