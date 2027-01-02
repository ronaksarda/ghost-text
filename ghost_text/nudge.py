"""Two short hints for the coding agent: "you changed code and ran no test since", and "the same command failed three
times the same way".

Plain code, no model. When in doubt it says nothing: a wrong hint costs the agent a turn. Only the standard library,
because the hook
loads this file by itself. Everything it needs to remember is a few small files in one folder per session.
"""

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

OFTEN = 3  # the same failure this many times is being stuck
PYTHON, SCRIPT = {".py"}, {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"}
CODE = (
    PYTHON
    | SCRIPT
    | {
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".swift",
        ".scala",
        ".ex",
        ".exs",
    }
)
SKIP = {"node_modules", "venv", "env", "site-packages", "dist", "build", "target", "vendor", "__pycache__"}
# files looked at to find the tests. shortcut: in a bigger project tests may be missed, and then nothing is said
MANY = 3000
TOP = {
    ".py": ("pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini"),
    ".go": ("go.mod",),
    ".rs": ("Cargo.toml",),
    **dict.fromkeys(SCRIPT, ("package.json",)),
}

LOOKS = {
    "grep",
    "rg",
    "cat",
    "bat",
    "echo",
    "printf",
    "git",
    "gh",
    "ls",
    "dir",
    "head",
    "tail",
    "less",
    "find",
    "fd",
    "which",
    "where",
    "type",
    "sed",
    "awk",
    "cd",
    "mkdir",
    "rm",
    "cp",
    "mv",
    "touch",
    "chmod",
    "pip",
    "pip3",
    "pipx",
    "apt",
    "apt-get",
    "brew",
    "code",
    "wc",
    "diff",
    "tree",
    "get-content",
    "select-string",
    "test-path",
    "write-output",
    "write-host",
    "set-location",
}
RUNNERS = {
    "pytest",
    "py.test",
    "unittest",
    "tox",
    "nox",
    "jest",
    "vitest",
    "mocha",
    "ava",
    "rspec",
    "phpunit",
    "ctest",
    "playwright",
    "cypress",
    "check",
}
TEST_WORD = re.compile(r"(--)?tests?([:_-][\w:-]*)?|test_[^/\\]*\.py|[^/\\]*_test\.py|[^/\\]*\.(test|spec)\.\w+", re.I)


def is_test(command: str) -> bool:
    """Does this command run tests? It leans to yes: then nothing is said."""
    command = command[:4000]
    if not re.search(r"\s-c\s", command):
        # a message that talks about tests runs none
        command = re.sub(r"\"[^\"\n]*\s[^\"\n]*\"|'[^'\n]*\s[^'\n]*'", "''", command)
    for part in re.split(r"[;&|\n(){}]+", command):
        words = [w.strip("\"'") for w in part.split()]
        while words and re.fullmatch(r"\w+=.*", words[0]):
            words.pop(0)
        names = [re.split(r"[/\\]", w)[-1].lower().removesuffix(".exe") for w in words]
        if not names or names[0] in LOOKS or {"install", "add", "i", "uninstall"} & set(names[1:4]):
            continue
        if names[0] in RUNNERS or any(n in RUNNERS or TEST_WORD.fullmatch(n) for n in names[1:]):
            return True
    return False


def _read(path: Path) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            return f.read(100_000)
    except OSError:
        return ""


def _files(top: Path):
    seen = 0
    for folder, inside, names in os.walk(top):
        inside[:] = sorted(d for d in inside if d not in SKIP and not d.startswith("."))
        for name in names:
            seen += 1
            if seen > MANY:
                return
            yield Path(folder, name)


def _python(top: Path) -> str | None:
    tests = [f for f in _files(top) if re.fullmatch(r"test_.*\.py|.*_test\.py", f.name)]
    if not tests:
        return None
    own = next(
        (
            p
            for p in (".venv/Scripts/python.exe", ".venv/bin/python", "venv/Scripts/python.exe", "venv/bin/python")
            if (top / p).is_file()
        ),
        None,
    )
    python = own or ("python" if shutil.which("python") else "python3")
    setup = "".join(
        _read(top / name)
        for name in ("pyproject.toml", "setup.cfg", "tox.ini", "requirements.txt", "requirements-dev.txt")
    ) + "".join(map(_read, tests[:20]))
    if "pytest" in setup or (top / "pytest.ini").is_file() or "unittest" not in setup:
        return f"{python} -m pytest"
    folder = next((d for d in ("tests", "test") if (top / d).is_dir()), None)
    return f"{python} -m unittest" + (f" discover -s {folder}" if folder else "")


def _npm(top: Path) -> str | None:
    try:
        script = json.loads(_read(top / "package.json"))["scripts"]["test"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(script, str) or not script.strip() or "no test specified" in script:
        return None
    locks = {
        "pnpm-lock.yaml": "pnpm test",
        "yarn.lock": "yarn test",
        "bun.lock": "bun run test",
        "bun.lockb": "bun run test",
    }
    return next((say for lock, say in locks.items() if (top / lock).is_file()), "npm test")


def how_to_test(changed: Path, root: Path) -> str | None:
    """The project's own test command for this file, or None. Its words are ours: nothing a project wrote gets into
    it."""
    kind, folders = changed.suffix.lower(), [p for p in changed.parents if p == root or root in p.parents]
    top = next((p for p in folders if any((p / name).is_file() for name in TOP.get(kind, ()))), root)
    command = None
    if kind in PYTHON:
        command = _python(top)
    elif kind in SCRIPT:
        command = _npm(top)
    elif kind == ".go" and any(f.name.endswith("_test.go") for f in _files(top)):
        command = "go test ./..."
    elif kind == ".rs" and any(f.suffix == ".rs" and "#[test]" in _read(f) for f in _files(top)):
        command = "cargo test"
    if not command and shutil.which("make") and re.search(r"^test\s*:", _read(root / "Makefile"), re.M):
        top, command = root, "make test"
    where = top.relative_to(root).as_posix()
    if not command or not re.fullmatch(r"[\w./-]{1,80}", where):
        return None
    return f"`{command}`" + (f" in {where}" if where != "." else "")


# ---- not done yet ----


def _time(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _mark(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def changing(log: Path, folder: str, file: str) -> None:
    """The agent is about to write this file. Whether it did is seen later, by the time on the file."""
    path = Path(os.path.abspath(os.path.join(folder, file)))
    mark = log / "changed" / hashlib.sha256(str(path).encode("utf-8", "replace")).hexdigest()[:24]
    # the first time since the last test run is the one to compare with
    if path.suffix.lower() in CODE and _time(mark) <= _time(log / "tested"):
        _mark(mark, json.dumps([str(path), _time(path)]))


def ran(log: Path, folder: str, command: str) -> None:
    """This command worked."""
    _failures(log, folder, command).unlink(missing_ok=True)
    if is_test(command):
        _mark(log / "tested")


def not_done(log: Path, folder: str) -> str | None:
    """What to tell the agent when it wants to stop, or None. After that it is quiet until a test ran: the person may
    not want one."""
    # shortcut: code changed by a shell command (sed, a script) is not seen, add it when the test in eval/drive.py shows
    # that it matters
    tested, told = _time(log / "tested"), _time(log / "told")
    if told > tested:
        return None
    here = Path(os.path.abspath(folder))
    root = next((p for p in (here, *here.parents) if (p / ".git").exists()), here)
    for mark in sorted((log / "changed").glob("*")):
        try:
            name, before = json.loads(mark.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        file = Path(name)
        now = _time(file)
        if now > tested and now != before and root in file.parents and (command := how_to_test(file, root)):
            _mark(log / "told")
            return f"Ghost Text: you changed code and ran no test since: run {command}, or say why not."
    return None


# ---- stuck ----


def _failures(log: Path, folder: str, command: str) -> Path:
    return (
        log
        / "failed"
        / hashlib.sha256(f"{' '.join(command.split())}\n{folder}".encode("utf-8", "replace")).hexdigest()[:24]
    )


def stuck(log: Path, folder: str, command: str, error: str) -> str | None:
    """Count this failure. What to tell the agent when it is the third in a row with the same error, else None."""
    if is_test(command):
        _mark(log / "tested")
    # How long it took and where memory was say nothing about the error. Other numbers do: 2 failed tests after 3 is
    # getting somewhere.
    same = hashlib.sha256(
        re.sub(r"\d+(\.\d+)?\s*(ms|s|sec|seconds?)\b|0x[0-9a-f]+|\d\d:\d\d:\d\d(\.\d+)?", "", error).encode(
            "utf-8", "replace"
        )
    ).hexdigest()[:24]
    path, times = _failures(log, folder, command), 0
    try:
        before, count = path.read_text(encoding="utf-8").split()
        times = int(count) if before == same else 0
    except (OSError, ValueError):
        pass
    _mark(path, f"{same} {times + 1}")
    if times + 1 != OFTEN:
        return None
    return f"Ghost Text: this command failed {OFTEN} times with the same error: change what causes it before you run it again, or ask the user."
