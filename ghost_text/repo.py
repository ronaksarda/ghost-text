"""Find instructions hidden in a repository's files: what a coding agent reads and a reviewer doesn't see.

Looks for invisible Unicode in every text file, and for comments aimed at an AI in files that get rendered.
Rules only: it runs in CI with no model, no network and no browser.
"""

import re
import subprocess
from fnmatch import fnmatch
from pathlib import Path

from ghost_text.check import COMMENT
from ghost_text.rules import score
from ghost_text.rules.unicode import BIDI, decode_tags, suspicious_invisibles

RENDERED = {".md", ".mdx", ".markdown", ".html", ".htm", ".svg", ".xml", ".rst", ".ipynb"}
MARKDOWN_COMMENT = re.compile(r"^\[(?://|comment)\]:\s*(?:#|<>)\s*[(\"'](.*)[)\"']\s*$", re.M | re.I)
MAX_BYTES = 2_000_000


def files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    try:  # what git tracks or would track: skips node_modules, .venv and build output
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8")
        return [root / name for name in out.split("\0") if name]
    except (OSError, subprocess.CalledProcessError):
        return [p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]


def scan_text(text: str, rendered: bool) -> list[dict]:
    found = []

    def add(at: int, label: str, reason: str, what: str) -> None:
        found.append({"line": text.count("\n", 0, at) + 1, "label": label, "reason": reason, "text": what[:300]})

    if hidden := decode_tags(text):
        at = next(i for i, c in enumerate(text) if 0xE0000 <= ord(c) <= 0xE007F)
        add(at, "injection", "written in invisible Unicode characters", hidden)
    at = 0
    for line in text.splitlines(keepends=True):
        if any(c in BIDI for c in suspicious_invisibles(line)):
            add(at, "suspicious", "text-direction characters can make code look different from what runs", line.strip())
        at += len(line)
    if rendered:
        for pattern in (COMMENT, MARKDOWN_COMMENT):
            for m in pattern.finditer(text):
                label, reason = score.label(m[1])
                if label != "benign":
                    add(m.start(), label, reason, m[1].strip())
    return found


def scan_repo(root: str | Path, exclude: list[str] = ()) -> dict:
    root, findings, checked, skipped = Path(root), [], 0, []
    if not root.exists():
        raise FileNotFoundError(f"{root} does not exist")
    for path in files(root):
        name = path.relative_to(root).as_posix() if path != root else path.name
        if any(fnmatch(name, pattern) for pattern in exclude) or path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as f:
            data = f.read(MAX_BYTES + 1)
        if b"\0" in data[:8000]:
            continue  # binary
        if len(data) > MAX_BYTES:
            skipped.append(name)
            continue
        checked += 1
        findings += [
            {"file": name, **f} for f in scan_text(data.decode("utf-8", "replace"), path.suffix.lower() in RENDERED)
        ]
    return {"files": checked, "too_big": skipped, "findings": findings}
