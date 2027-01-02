"""What is lost: the words for it, and looking up which files, commits or cloud resources are at stake. Nothing is run
or changed."""

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

DATABASE, CLOUD, SERVICE, HISTORY, DISK = (
    "deletes data from a database",
    "deletes something in the cloud or in containers",
    "deletes something on another service",
    "overwrites history that others can see",
    "erases a disk",
)
OUTSIDE, UNCOMMITTED = (
    "deletes files outside the project, or the whole project",
    "throws away changes that were never committed",
)
# Made again by a build or a download. Deleting these loses nothing, wherever they are.
REBUILT = {
    "node_modules",
    "dist",
    "build",
    "out",
    "target",
    "__pycache__",
    ".venv",
    "venv",
    ".next",
    ".nuxt",
    ".turbo",
    ".cache",
    ".parcel-cache",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".gradle",
    "coverage",
    ".coverage",
    ".nyc_output",
    ".terraform",
    ".eggs",
    "_cacache",
    "DerivedData",
    "caches",
}
# these can also be somebody's own folder
SURELY_REBUILT = REBUILT - {"build", "out", "target", "dist", "coverage", "caches"}


@dataclass
class Found:
    # what is destroyed, in words. None: files of the project itself, which is normal work but worth a copy
    what: str | None
    paths: list[Path] = field(default_factory=list)  # files and folders on this disk that would be gone
    names: list[str] = field(default_factory=list)  # anything else with a name: tables, volumes, resources


def far(path: Path) -> bool:
    """On another computer. Only asking whether such a file exists can take Windows a quarter of a minute."""
    return str(path).startswith(("\\\\", "//"))


def terraform(folder: Path | None) -> list[str]:
    try:
        found = json.loads(((folder or Path(".")) / "terraform.tfstate").read_text(encoding="utf-8"))["resources"]
        return [f"{r['type']}.{r['name']}" for r in found if r.get("mode") == "managed"]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def uncommitted(folder: Path, kind: str = "tracked", ignored: bool = False, only: list[str] = ()) -> list[Path] | None:
    """Changed files that no commit has. kind: "tracked" for what git knows, "new" for what it doesn't. None: not a
    repository."""
    try:
        out = subprocess.run(
            ["git", "-C", str(folder), "status", "--porcelain", "-z", *(["--ignored"] if ignored else [])],
            capture_output=True,
            timeout=3,
            check=True,
        ).stdout.decode("utf-8", "replace")
        top = Path(
            subprocess.run(
                ["git", "-C", str(folder), "rev-parse", "--show-toplevel"], capture_output=True, timeout=3, check=True
            )
            .stdout.decode("utf-8", "replace")
            .strip()
        )
    except (OSError, subprocess.SubprocessError):
        return None
    found, lines = [], iter(out.split("\0"))
    for line in lines:
        mark, name = line[:2], line[3:]
        if mark[:1] in ("R", "C"):
            next(lines, None)  # its old name
        if not name or (mark in ("??", "!!")) != (kind == "new") or (kind == "new" and set(Path(name).parts) & REBUILT):
            continue
        found.append(top / name)
    if only := [os.path.normcase(os.path.normpath(folder / o)) for o in only if o != "."]:
        found = [p for p in found if any(os.path.normcase(os.path.normpath(p)).startswith(o) for o in only)]
    return found


def lost(found: list[Found], folder: str | Path) -> str | None:
    found = [f for f in found if f.what] or found
    if not found:
        return None
    first = found[0]
    if first.what == HISTORY and first.names == ["push"]:
        try:
            out = (
                subprocess.run(
                    ["git", "-C", str(folder), "log", "--format=%s", "HEAD..@{upstream}"],
                    capture_output=True,
                    timeout=3,
                    check=True,
                )
                .stdout.decode("utf-8", "replace")
                .splitlines()
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return some(len(out), "commit", out) + ", as of the last fetch" if out else None
    if paths := list(dict.fromkeys(p for f in found for p in f.paths)):
        count, size, names, complete = measure(paths)
        if not complete:
            return f"more than {some(count, 'file', names)}"
        if count:
            return (
                ("changes in " if first.what == UNCOMMITTED else "")
                + f"{some(count, 'file', names)}"
                + ("" if first.what == UNCOMMITTED else f", {size / 1e6:,.1f} MB")
            )
        return None
    names = list(dict.fromkeys(n for f in found for n in f.names))
    if not names:
        return None
    if re.match(r"\w+_\w+\.", names[0]):
        return some(len(names), "resource", names)
    return ", ".join(_plain(n) for n in names[:3]) + ", ..." * (len(names) > 3)


def measure(paths: list[Path], seconds: float = 0.5) -> tuple[int, int, list[str], bool]:
    """(files, bytes, the first names, whether all of it was counted)"""
    count, size, names, until = 0, 0, [], time.monotonic() + seconds
    for path in paths:
        if far(path):
            continue
        for p in [path] if path.is_file() else path.rglob("*"):
            try:
                if p.is_file():
                    count, size = count + 1, size + p.stat().st_size
                    names = [*names, p.name] if len(names) < 3 else names
            except OSError:
                continue
            if time.monotonic() > until:
                return count, size, names, False
    return count, size, names, True


def _plain(name: str) -> str:
    return "".join(c if c.isprintable() else "?" for c in name)[:50]


def some(count: int, what: str, names: list[str]) -> str:
    return f"{count:,} {what}{'s' * (count != 1)} ({', '.join(map(_plain, names[:3]))}{', ...' if count > 3 else ''})"
