"""Follows a command from left to right and notes what it would destroy.

Each program that would really start is looked at with its own arguments. Scripts on this disk, npm scripts, make
targets and code given
to python or node are opened and read the same way. Cloud tools, databases and the like are in known_tools.py.
"""

import base64
import binascii
import json
import os
import re
import tempfile
import time
from pathlib import Path

from ghost_text.destroys import known_tools
from ghost_text.destroys.known_tools import LOCAL
from ghost_text.destroys.losses import (
    DATABASE,
    DISK,
    HISTORY,
    OUTSIDE,
    REBUILT,
    SERVICE,
    UNCOMMITTED,
    Found,
    far,
    terraform,
    uncommitted,
)
from ghost_text.destroys.shell import LONGEST, UNKNOWN, Command, read
from ghost_text.destroys.sql import sql

DEEPEST = 5  # a script that starts a script that starts a script ...
TEMPORARY = ("/tmp", "/var/tmp", "/private/tmp")
CACHES = re.compile(
    r"/\.cache/(?!ghost-text)[^/]+/|/Library/Caches/|/\.npm/|/npm-cache/|/\.cargo/registry|/\.gradle/caches|/\.m2/repository|/\.nuget/packages|/go/pkg/mod|/var/lib/apt/lists|/var/cache/",
    re.I,
)
JS_STRING = r"(?:\"((?:\\.|[^\"\\\n])*)\"|'((?:\\.|[^'\\\n])*)'|`((?:\\.|[^`\\])*)`)"
JS_DELETES = re.compile(
    r"(?:(?<![\w.$])|(?<=fs\.)|(?<=fsp\.)|(?<=promises\.)|(?<=Utils\.)|(?<=File\.)|(?<=Dir\.)|(?<=Deno\.)|(?<=shell\.)|(?<=\)\.))(?:rmSync|rmdirSync|rm|rmdir|unlinkSync|rimraf(?:\.sync)?|removeSync|emptyDirSync|rm_rf|rm_r|remove_dir|remove_entry_secure|removeSync|rmtree|remove_tree|unlink)\b[\s(]*(?:glob\s*\(\s*)?(?:(?:File\.expand_path|path\.(?:join|resolve))\s*\(\s*)?((?:os|require\(['\"](?:node:)?os['\"]\))\.homedir\(\)|process\.env\.HOME|Dir\.home|\$ENV\{HOME\}|ENV\[['\"]HOME['\"]\]|[A-Za-z_$]\w*)?\s*[,+.]?\s*(?:"
    + JS_STRING
    + ")?"
)
JS_RUNS = re.compile(
    r"\b(?:execSync|exec|execFileSync|spawnSync|spawn|system|shell_exec|passthru|\$)\s*\(?\s*"
    + JS_STRING
    + r"(?:\s*,\s*(\[[^\]]*\]))?"
)
JS_SQL = re.compile(
    r"\b(?:query|execute|exec|raw|unsafe|\$executeRawUnsafe|\$executeRaw|\$queryRawUnsafe|do|run)\s*\(?\s*" + JS_STRING
)
JS_CALLS = re.compile(r"\b(?:fetch|axios\.delete|axios|got\.delete|request)\s*\(\s*" + JS_STRING + r"(.{0,200})", re.S)
# find these anywhere and nothing is lost
CHEAP = re.compile(r"-i?name\s+(__pycache__|node_modules|\.DS_Store|\*\.(pyc|tmp|o|class|swp))( |$)")
SQL_CLIENTS = {
    "psql",
    "mysql",
    "mariadb",
    "sqlite3",
    "sqlite",
    "sqlcmd",
    "mongosh",
    "mongo",
    "redis-cli",
    "valkey-cli",
    "clickhouse-client",
    "clickhouse",
    "duckdb",
    "cqlsh",
    "snowsql",
    "pgcli",
    "mycli",
    "usql",
    "osql",
    "cockroach",
    "litecli",
}
# Programs that only start another one: name -> options of theirs that take a value
STARTS = {
    "sudo": "-u -g -h -p -C -T -U",
    "doas": "-u -C",
    "env": "-u -C -S",
    "command": "",
    "builtin": "",
    "exec": "-a",
    "nohup": "",
    "nice": "-n",
    "ionice": "-c -n -p",
    "timeout": "-s -k --signal --kill-after",
    "gtimeout": "-s -k",
    "stdbuf": "-i -o -e",
    "setsid": "",
    "caffeinate": "-t -w",
    "chronic": "",
    "winpty": "",
    "npx": "-p --package",
    "bunx": "",
    "uvx": "",
    "watch": "-n -d",
    "strace": "-e -o -p",
    "start-process": "",
    "unbuffer": "",
    "busybox": "",
    "gosu": "",
    "noglob": "",
    "wsl": "-d -u --distribution --user --cd",
    "then": "",
    "do": "",
}


def _name(word: str) -> str:
    name = re.split(r"[/\\]", word)[-1] or word
    return re.sub(r"\.(exe|cmd|bat|com)$", "", name, flags=re.I).lower() if name not in (".",) else name


def _unwrap(words: list[str]) -> tuple[list[str], str]:
    """Without sudo, env, timeout and the like. The second part says where it runs: "", "ssh" or "container"."""
    for _ in range(10):
        if not words:
            return words, ""
        name = _name(words[0])
        two = [w.lower() for w in words[:2]]
        if re.match(r"[A-Za-z_]\w*=", words[0]):
            words = words[1:]
        elif name in STARTS:
            rest, valued = words[1:], STARTS[name].split()
            if name == "command" and rest[:1] and rest[0] in ("-v", "-V"):
                return [], ""
            while rest and (rest[0].startswith("-") or (name == "env" and re.match(r"\w+=", rest[0]))):
                if rest[0] == "--":
                    rest = rest[1:]
                    break
                rest = rest[2:] if rest[0] in valued else rest[1:]
            if name in ("timeout", "gtimeout", "gosu") and rest:
                rest = rest[1:]
            if name in ("npx", "bunx", "uvx") and rest:
                rest = [re.sub(r"(?<=\w)@[\w.^~-]+$", "", rest[0]), *rest[1:]]
            words = rest
        elif two in (
            ["uv", "run"],
            ["poetry", "run"],
            ["pipenv", "run"],
            ["pdm", "run"],
            ["rye", "run"],
            ["hatch", "run"],
            ["bundle", "exec"],
            ["pnpm", "exec"],
            ["pnpm", "dlx"],
            ["yarn", "exec"],
            ["yarn", "dlx"],
            ["npm", "exec"],
            ["op", "run"],
            ["doppler", "run"],
            ["infisical", "run"],
            ["aws-vault", "exec"],
            ["conda", "run"],
            ["mise", "exec"],
        ):
            rest = words[2:]
            if "--" in rest[:6]:
                rest = rest[rest.index("--") + 1 :]
            while rest and rest[0].startswith("-"):
                rest = (
                    rest[2:]
                    if rest[0] in ("--with", "-n", "-p", "--python", "--project", "--directory", "--extra", "--group")
                    else rest[1:]
                )
            words = rest
        elif name == "ssh":
            rest = words[1:]
            while rest and rest[0].startswith("-"):
                rest = rest[2:] if re.fullmatch(r"-[ilpoFJLRDbcEeImOQSWw]", rest[0]) else rest[1:]
            return rest[1:], "ssh"
        elif name in ("docker", "podman", "nerdctl", "docker-compose", "kubectl", "oc") and "exec" in words[1:6]:
            rest = words[words.index("exec") + 1 :]
            if "--" in rest:
                return rest[rest.index("--") + 1 :], "container"
            while rest and rest[0].startswith("-"):
                rest = (
                    rest[2:]
                    if rest[0]
                    in (
                        "-e",
                        "-u",
                        "-w",
                        "--env",
                        "--user",
                        "--workdir",
                        "--env-file",
                        "--index",
                        "-n",
                        "-c",
                        "--namespace",
                        "--container",
                    )
                    else rest[1:]
                )
            return rest[1:], "container"
        elif (
            name in ("heroku", "fly", "flyctl", "railway", "supabase")
            and len(words) > 2
            and words[1] in ("run", "ssh")
            and "--" in words
        ):
            return words[words.index("--") + 1 :], "container"
        else:
            return words, ""
    return words, ""


class Look:
    """One command line, followed from left to right."""

    def __init__(
        self,
        folder: Path,
        powershell: bool = False,
        depth: int = 0,
        place: str = "here",
        env: dict | None = None,
        now: Path | None = None,
        until: float = 0,
    ):
        self.home = folder  # the project
        self.now: Path | None = now or folder  # where the command stands after a cd. None when that can't be known
        self.powershell, self.depth, self.place = powershell, depth, place  # place: here, remote (ssh) or container
        self.env: dict = env if env is not None else {}
        self.found: list[Found] = []
        self.there: str | None = None  # the folder on another computer, after a cd there
        self.until = until or time.monotonic() + 2

    # -- words --

    def _value(self, part: tuple) -> list[str]:
        if part[0] == "text":
            return [part[1]]
        if part[0] == "list":
            return [v for w in part[1] for v in self.expand(w)]
        if part[0] == "run":
            run = part[1].strip()
            if re.match(r"mktemp\b|New-TemporaryFile", run):
                return [tempfile.gettempdir() + "/x"]
            if m := re.match(r"'?Join-Path'?\s+(.+)", run, re.I | re.S):
                parts = [
                    v
                    for c in read(m[1], True)
                    if isinstance(c, Command)
                    for w in c.words
                    for v in self.expand(w)
                    if not v.startswith("-")
                ]
                return ["/".join(parts)] if parts else [UNKNOWN]
            if m := re.fullmatch(r"(?:ls|find|dir|gci|Get-ChildItem)\s+([^\s$`;|&-]\S*)", run):
                return [m[1].strip("\"'").rstrip("/") + "/*"]
            if run in ("pwd", "Get-Location") and self.now:
                return [self.now.as_posix()]
            if run.startswith("git rev-parse --show-toplevel"):
                return [self.home.as_posix()]
            return [UNKNOWN]
        name = part[1]
        if name in self.env:
            value = self.env[name]
            return value if isinstance(value, list) else [value]
        if name.upper() in ("HOME", "USERPROFILE"):
            return ["~"]
        if name.upper() == "PWD" and self.now:
            return [self.now.as_posix()]
        if name.upper() in ("TMPDIR", "TEMP", "TMP", "RUNNER_TEMP"):
            return [tempfile.gettempdir()]
        known = self.variable(name) if self.place == "here" else ""
        if re.match(r"/\w|[A-Za-z]:[/\\]", known) and ";" not in known and len(known) < 300:
            return [known]  # $env:APPDATA, $XDG_DATA_HOME
        return [part[2] if len(part) > 2 and part[2] else UNKNOWN]

    def expand(self, word: list) -> list[str]:
        if all(p[0] == "text" for p in word):
            return ["".join(p[1] for p in word)]
        if time.monotonic() > self.until:
            raise TimeoutError
        values = [""]
        for part in word[:200]:
            options = self._value(part)
            values = [v + o for v in values for o in options][:50]
        return values

    def locate(self, target: str) -> tuple[Path | None, str]:
        """(the folder or file a word means, and how much of it that is: "" it, "glob" all that is in it, "some" of what
        is in it, or
        "var" something in it that can't be known)"""
        target = re.sub(r"^~(?=[/\\]|$)", lambda m: Path.home().as_posix(), target.removeprefix("Filesystem::"))
        target = re.sub(r"^%(USERPROFILE|HOME)%", lambda m: Path.home().as_posix(), target, flags=re.I)
        target = re.sub(r"^%(TEMP|TMP)%", lambda m: tempfile.gettempdir(), target, flags=re.I)
        # a Windows path, looked at on another system
        if os.name != "nt" and (self.powershell or re.match(r"[A-Za-z]:\\", target)):
            target = re.sub(r"^(?=[A-Za-z]:/)", "/", target.replace("\\", "/"))
        cut = min((target.find(c) for c in "*?[" + UNKNOWN if c in target), default=-1)
        kind = "" if cut < 0 else "var" if target[cut] == UNKNOWN else "glob"
        if target.startswith("~"):
            return Path.home().parent / target[1:], ""  # somebody else's home
        start = target if cut < 0 else target[:cut]
        if (kind == "var" and not start) or "%" in start:
            return None, kind
        if kind == "glob":
            at = max(target.rfind("/", 0, cut), target.rfind("\\", 0, cut)) + 1
            if re.split(r"[/\\]", target[at:])[0] not in ("*", "**", ".*", "*.*", "{*,.*}"):  # *.log is not everything
                start, kind = target[:at], "some"
        elif kind and not start.endswith(("/", "\\")) and start:
            kind = ""  # build$x: the name itself is enough
        # Git Bash writes C:/ as /c/
        if os.name == "nt" and self.place == "here" and (drive := re.match(r"/([a-z])(/.*)?$", start, re.I)):
            start = f"{drive[1]}:{drive[2] or '/'}"
        if not self.now and not re.match(r"[/\\]|[a-z]:", start, re.I):
            return None, kind
        try:
            return Path(os.path.normpath((self.now or self.home) / (start or "."))), kind
        except (OSError, ValueError):
            return None, kind

    def stays(self, target: str, whole: bool = True) -> bool:
        """Whether deleting this loses nothing outside the project."""
        path, kind = self.locate(target)
        if path is None or self.place == "container":
            return True
        if self.place == "remote":
            full = target if re.match(r"[/~]|[a-z]:", target, re.I) else f"{self.there}/{target}" if self.there else ""
            return (
                not full
                or bool(re.match(r"/(var/)?tmp/.", full))
                or full.rstrip("/").rpartition("/")[2] in REBUILT
                or bool(CACHES.search(full + "/"))
            )
        key, home = os.path.normcase(path), os.path.normcase(self.home)
        if key == home:
            # ./$x is something in the project, not all of it
            return kind in ("var", "some") or (kind == "glob" and not whole)
        if home.startswith(key.rstrip("/\\") + os.sep):
            return False
        for temp in (Path(tempfile.gettempdir()), *(self.home / t for t in TEMPORARY)):
            temp = os.path.normcase(os.path.normpath(temp))
            if key.startswith(temp + os.sep) or (key == temp and kind):
                return True
        # started in the home folder: that is no project
        whole_home = key != os.path.normcase(Path.home()) and home in (
            os.path.normcase(Path.home()),
            os.path.normcase(Path(home).anchor),
        )
        return (
            (key.startswith(home + os.sep) and not whole_home)
            or path.name in REBUILT
            or bool(CACHES.search(path.as_posix() + "/"))
        )

    def real(self, target: str, path: Path | None, kind: str) -> list[Path]:
        """What is on this disk now. A pattern stands for the files that fit it, not for their folder."""
        if path is None or self.place != "here" or far(path):
            return []
        if kind not in ("glob", "some"):
            return [path] if kind != "var" else []
        from glob import escape, iglob
        from itertools import islice

        at = min(target.find(c) for c in "*?[" if c in target)
        at = max(target.rfind("/", 0, at), target.rfind("\\", 0, at)) + 1
        return [
            Path(p)
            for p in islice(
                iglob(os.path.join(escape(str(path)), target[at:].split(UNKNOWN)[0] or "*"), recursive=True), 6000
            )
        ]

    # -- commands --

    def add(self, what: str | None, paths=(), names=()) -> None:
        self.found.append(Found(what, [p for p in paths if p], [n for n in names if n and UNKNOWN not in n]))

    def inside(self, command: str, powershell: bool | None = None, place: str | None = None) -> None:
        """Another command line inside this one."""
        if self.depth >= DEEPEST or not command.strip():
            return
        look = type(self)(
            self.home,
            self.powershell if powershell is None else powershell,
            self.depth + 1,
            place or self.place,
            self.env,
            self.now,
            self.until,
        )
        look.there = self.there
        look.all(command)
        self.found += look.found

    def all(self, command: str) -> list[Found]:
        places = []
        for command in read(command[:LONGEST], self.powershell, self.until):
            if time.monotonic() > self.until:
                raise TimeoutError
            if command == "(":
                places.append(self.now)
            elif command == ")":
                self.now = places.pop() if places else self.now
            else:
                self.one(command)
        return self.found

    def one(self, command: Command) -> None:
        for run in command.runs:
            self.inside(run)
        for how, word in command.into:
            for target in self.expand(word):
                self.overwrite(target, how, bool(command.words))
        words = []
        for word in command.words:
            first = word[0][1] if word and word[0][0] == "text" else ""
            if not words and (m := re.match(r"(?:\$env:)?([A-Za-z_]\w*)\+?=", first)) and not self.powershell:
                self.env[m[1]] = [v[m.end() :] for v in self.expand(word)]
                continue
            words += self.expand(word)
        # foreach ($d in 'a','b')
        if self.powershell and len(words) > 2 and words[1] == "in" and command.words[0][0][0] == "var":
            self.env[command.words[0][0][1]] = [v for w in words[2:] for v in w.split(",") if v]
            return
        if words and command.runs and re.match(r"\[(System\.)?IO\.(Directory|File)\]::Delete", words[0], re.I):
            inner = [
                v
                for c in read(command.runs[0], True)
                if isinstance(c, Command)
                for w in c.words
                for v in self.expand(w)
            ]
            return self.remove("rm", ["-r", *[v for w in inner[:1] for v in w.split(",")[:1]]], Command())
        if self.powershell and len(words) > 2 and words[1] == "=" and command.words[0][0][0] == "var":
            self.env[command.words[0][0][1]] = (
                self._value(("run", " ".join("'" + w + "'" for w in words[2:])))
                if words[2].lower() == "join-path"
                else words[2:]
            )
            return
        while words and words[0] in (
            "if",
            "then",
            "else",
            "elif",
            "do",
            "while",
            "until",
            "!",
            "{",
            "}",
            "time",
            "fi",
            "done",
            "esac",
            "export",
            "local",
            "declare",
            "readonly",
        ):
            if words.pop(0) in ("export", "local", "declare", "readonly"):
                for w in words:
                    name, equals, value = w.partition("=")
                    if equals:
                        self.env[name] = value
                return
        if words and words[0] in ("for", "select", "foreach") and len(words) > 2:
            self.env[words[1]] = words[3:] if words[2] == "in" else UNKNOWN
            return
        self.program(words, command)

    def overwrite(self, target: str, how: str, has_command: bool) -> None:
        if re.match(r"(/dev/([shv]d|xvd|nvme|disk|rdisk|mapper/)|\\\\\.\\PhysicalDrive)", target, re.I):
            self.add(DISK, names=[target])
        elif (
            how == ">"
            and self.place == "here"
            and not self.stays(target)
            and (path := self.locate(target)[0])
            and not far(path)
        ):
            try:  # a new file outside the project destroys nothing. Emptying one does
                if not has_command or self.holds(path):
                    self.add("empties a file outside the project", [path])
            except OSError:
                pass

    # -- looks at this computer. The website has its own version of these --

    def variable(self, name: str) -> str:
        return os.environ.get(name, "")

    def holds(self, path: Path) -> bool:
        return path.is_file() and path.stat().st_size > 0 and not str(path).startswith("/dev")

    def exists(self, path: Path) -> bool:
        return path.exists()

    def changed(self, where: Path, kind: str, ignored: bool, only: list[str]) -> list[Path] | None:
        return uncommitted(where, kind, ignored, only)

    def resources(self, folder: Path | None) -> list[str]:
        return terraform(folder)

    def producer(self, command: Command) -> Command | None:
        """What a pipe starts with, past filters such as grep and sort."""
        source = command.source
        while source and source.source and source.words:
            name = _name(self.expand(source.words[0])[0])
            if name not in (
                "grep",
                "sort",
                "uniq",
                "head",
                "tail",
                "tr",
                "sed",
                "awk",
                "tee",
                "where-object",
                "where",
                "?",
                "select-object",
                "sort-object",
                "cut",
                "foreach-object",
                "%",
            ):
                break
            source = source.source
        return source

    def piped(self, command: Command) -> str | None:
        """The text a command reads from its input, when it can be known."""
        if command.text is not None:
            return command.text
        for word in command.reads:
            return self.file(self.expand(word)[0], True)
        source = command.source
        if not source or not source.words:
            return None
        words = [w for word in source.words for w in self.expand(word)]
        name, rest = _name(words[0]), words[1:]
        if name in ("echo", "printf", "write-output"):
            return " ".join(w for w in rest if not re.fullmatch(r"-[neE]+", w)).replace("\\n", "\n")
        if name in ("cat", "type", "get-content", "gc"):
            return (
                source.text
                if source.text is not None
                else "\n".join(filter(None, (self.file(r, True) for r in rest))) or None
            )
        if name == "base64" and any(re.match(r"-[dD]|--decode", w) for w in rest) and (text := self.piped(source)):
            try:
                return base64.b64decode("".join(text.split())).decode("utf-8", "replace")
            except (binascii.Error, ValueError):
                return None
        return None

    def file(self, name: str, mine: bool = False) -> str | None:
        """A script on this disk. Only short ones are read, and only here: what is on a server can't be known."""
        path, kind = self.locate(name)
        # mine: what is sent to a container or server comes from here
        if path is None or kind or (self.place != "here" and not mine) or far(path):
            return None
        try:
            if path.is_file() and path.stat().st_size <= LONGEST:
                return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        return None

    def program(self, words: list[str], command: Command) -> None:
        words, place = _unwrap(words)
        if place == "ssh":
            return (
                self.inside(" ".join(words), False, "remote")
                if words
                else self.inside(self.piped(command) or "", False, "remote")
            )
        if place == "container":
            inner = type(self)(self.home, False, self.depth + 1, "container", self.env, self.now, self.until)
            if inner.depth <= DEEPEST:
                inner.program(words, command)
                self.found += inner.found
            return
        if not words:
            return
        name, args = _name(words[0]), words[1:]
        if name == "xargs":
            return self.xargs(args, command)
        if any(
            a in ("--help", "-WhatIf", "--dry-run", "--dryrun", "--what-if", "--dry-run=client", "--dry-run=server")
            for a in args
        ) or args[:1] == ["help"]:
            return
        if name in ("cd", "pushd", "set-location", "sl", "chdir"):
            to = [a for a in args if not a.startswith("-") and a.lower() != "/d"]
            if self.place == "remote":
                self.there = (
                    None
                    if not to or UNKNOWN in to[0]
                    else to[0]
                    if re.match(r"[/~]", to[0])
                    else f"{self.there}/{to[0]}"
                    if self.there
                    else None
                )
            self.now = self.locate(to[0])[0] if to else None if args else Path.home()
        elif name in ("bash", "sh", "zsh", "dash", "ksh", "fish", "pwsh", "powershell", "cmd"):
            self.shell(name, args, command)
        elif name == "su":
            self.inside(next((args[k + 1] for k, a in enumerate(args[:-1]) if a in ("-c", "--command")), ""), False)
        elif name in ("eval", "iex", "invoke-expression"):
            self.inside(" ".join(args) or self.piped(command) or "")
        elif name in ("source", ".") and args:
            self.inside(self.file(args[0]) or "")
        elif re.fullmatch(r"python[\d.]*|py|node|nodejs|bun|deno|ruby|perl|php|tsx|ts-node", name) and not (
            name == "bun" and args[:1] == ["run"] and len(args) > 1 and "." not in args[1]
        ):
            self.interpreter(name, args, command)
        elif name in ("npm", "pnpm", "yarn", "bun"):
            self.package_script(name, args, command)
        elif name in ("make", "gmake", "just"):
            self.make(name, args)
        elif name in ("rm", "rmdir", "rd", "del", "erase", "remove-item", "ri", "unlink", "shred", "rimraf", "trash"):
            self.remove(name, args, command)
        elif name == "find":
            self.find(args)
        elif name == "git":
            self.git(args)
        elif name in SQL_CLIENTS:
            self.database(name, args, command)
        elif (
            re.search(r"[/\\]", words[0])
            and re.search(r"\.(sh|bash|zsh|ps1|py|js|mjs|cjs|rb|pl)$", words[0])
            or (re.search(r"[/\\]", words[0]) and (self.file(words[0]) or "").startswith("#!"))
        ):
            self.script(words[0])
        else:
            known_tools.look_at(self, name, args)

    def xargs(self, args: list[str], command: Command) -> None:
        while args and args[0].startswith("-"):
            args = args[2:] if re.fullmatch(r"-[InPLsdE]", args[0]) else args[1:]
        source = self.producer(command)
        words = [w for word in source.words for w in self.expand(word)] if source else []
        if words and _name(words[0]) in ("find", "fd", "ls", "get-childitem"):
            given = [w for w in words[1:] if not w.startswith("-")][:1] or ["."]
            only = re.search(r"-i?(?:name|filter|include)\s+(\S+)", " ".join(words), re.I)
            given = (
                []
                if CHEAP.search(" ".join(words))
                else [
                    g if any(c in g for c in "*?") else g.rstrip("/") + "/" + (only[1] if only else "*") for g in given
                ]
            )
        else:
            given = (self.piped(command) or UNKNOWN).split()[:200]
        if any("{}" in a for a in args):
            args = [v for a in args for v in ([a.replace("{}", g) for g in given] if "{}" in a else [a])]
        else:
            args = args + given
        self.program(args, Command())

    def shell(self, name: str, args: list[str], command: Command) -> None:
        powershell = name in ("pwsh", "powershell")
        for k, a in enumerate(args):
            low = a.lower()
            if name == "cmd":
                if low in ("/c", "/k"):
                    return self.inside(" ".join(args[k + 1 :]), True)
            elif powershell:
                if re.fullmatch(r"-(c|command)", low):
                    return self.inside(" ".join(args[k + 1 :]), True)
                if re.fullmatch(r"-(e|ec|enc|encodedcommand)", low) and args[k + 1 :]:
                    try:
                        return self.inside(base64.b64decode(args[k + 1]).decode("utf-16-le", "replace"), True)
                    except (binascii.Error, ValueError):
                        return None
                if low in ("-file", "-f") and args[k + 1 :]:
                    return self.inside(self.file(args[k + 1]) or "", True)
                if low in ("-executionpolicy", "-ep"):
                    continue
            elif re.fullmatch(r"-\w*n\w*", a) and "c" not in a:
                return None  # only checks the spelling
            elif re.fullmatch(r"-\w*c", a):
                return self.inside(args[k + 1] if args[k + 1 :] else "", False)
            if not a.startswith(("-", "/")) or (a.startswith("/") and name != "cmd"):
                if text := self.file(a):
                    self.inside(text, powershell or a.endswith(".ps1"))
                if not powershell or text:
                    return None
        if text := self.piped(command):
            self.inside(text, powershell)

    def script(self, path: str) -> None:
        text = self.file(path) or ""
        first = text.split("\n", 1)[0]
        if path.endswith(".ps1"):
            self.inside(text, True)
        elif m := re.search(r"\.(py|js|mjs|cjs|rb|pl)$", path) or re.search(
            r"(python|node|ruby|perl)", first if first.startswith("#!") else ""
        ):
            self.code(text, m[1].startswith("py"))
        elif path.endswith((".sh", ".bash", ".zsh")) or re.search(r"\b(ba|z|da|k)?sh\b", first):
            self.inside(text, False)

    def interpreter(self, name: str, args: list[str], command: Command) -> None:
        python = name.startswith("py")
        if name == "php" and args[:1] == ["artisan"]:
            return known_tools.look_at(self, "artisan", args[1:])
        for k, a in enumerate(args):
            if (
                re.fullmatch(r"--?(e|c|p|pe|eval|print|r|ne|E)|-[a-zA-Z]*[ec]", a)
                and not (python and a != "-c" and not a.endswith("c"))
                and args[k + 1 :]
            ):
                return self.code(args[k + 1], python)
            if python and a == "-m":
                module = args[k + 1] if args[k + 1 :] else ""
                return known_tools.look_at(self, {"django": "manage.py"}.get(module, module), args[k + 2 :])
            if a == "-":
                break
            if not a.startswith("-") and a not in ("run", "eval"):
                if Path(a).name == "manage.py":
                    return known_tools.look_at(self, "manage.py", args[k + 1 :])
                return self.code(self.file(a) or "", python)
        if text := self.piped(command):
            self.code(text, python)

    def package_script(self, name: str, args: list[str], command: Command) -> None:
        words = [a for a in args if not a.startswith("-")]
        if words[:1] in (["run"], ["run-script"]):
            words = words[1:]
        elif name == "npm" and words[:1] not in (["test"], ["start"], ["stop"], ["restart"]):
            return known_tools.look_at(self, name, args)
        elif words[:1] and words[0] in ("exec", "dlx", "x", "workspace"):
            return None
        try:
            scripts = json.loads(self.file("package.json") or "{}").get("scripts", {})
            for script in ("pre" + words[0], words[0], "post" + words[0]) if words else ():
                if isinstance(scripts.get(script), str):
                    self.inside(scripts[script], False)
            if (
                name in ("yarn", "pnpm", "bun")
                and words
                and words[0] not in scripts
                and words[0] not in ("npm", "yarn", "pnpm", "bun")
                and args[:1] == words[:1]
            ):
                self.program(args, command)  # yarn prisma ... starts a program
        except (ValueError, AttributeError):
            pass

    def make(self, name: str, args: list[str]) -> None:
        if any(re.fullmatch(r"-\w*n\w*|--just-print", a) for a in args):
            return
        text = next(
            filter(
                None,
                map(
                    self.file,
                    ("justfile", "Justfile", ".justfile")
                    if name == "just"
                    else ("GNUmakefile", "makefile", "Makefile"),
                ),
            ),
            "",
        )
        rules: dict[str, tuple[list[str], list[str]]] = {}
        now: list[str] = []
        for line in text.replace("\\\n", " ").splitlines():
            if line[:1] in (" ", "\t"):
                now.append(line.strip().lstrip("@-+"))
            elif m := re.match(r"([\w./-]+(?:\s+[\w./-]+)*)\s*:(?![=:])\s*([^#=]*)", line):
                now = []
                rules.update({target: (m[2].split(), now) for target in m[1].split() if target != ".PHONY"})
            elif m := re.match(r"(\w+)\s*[:?]?=\s*(.*)", line):
                self.env.setdefault(m[1], m[2])
        todo, done = (
            [a for a in args if a in rules]
            or (
                [next(iter(rules))] if rules and not [a for a in args if not a.startswith("-") and "=" not in a] else []
            ),
            set(),
        )
        while todo:
            target = todo.pop()
            if target in done or target not in rules:
                continue
            done.add(target)
            todo += rules[target][0]
            self.inside(
                "\n".join(re.sub(r"\$\((\w+)\)", r"${\1}", line).replace("$$", "$") for line in rules[target][1]), False
            )

    def remove(self, name: str, args: list[str], command: Command) -> None:
        flags = [a for a in args if re.match(r"-\w|--\w|/[sqf]$", a, re.I)]
        targets = [
            a for a in args if a not in flags and a != "--" and a.lower() not in ("silentlycontinue", "stop", "ignore")
        ]
        if self.powershell or name in ("rd", "del", "erase", "remove-item", "ri"):
            targets = [t for a in targets for t in a.split(",") if t]
        if (
            name in ("remove-item", "ri")
            and command.source
            and (not targets or any(t.startswith(UNKNOWN) for t in targets))
        ):
            source = self.producer(command)
            words = [w for word in source.words for w in self.expand(word)] if source else []
            if words and _name(words[0]) in ("get-childitem", "gci", "ls", "dir", "get-item", "gi"):
                only = re.search(r"-(?:filter|include)\s+(\S+)", " ".join(words), re.I)
                place = ([w for w in words[1:] if not w.startswith("-")] or ["."])[0]
                place = "." if only and place == only[1] else place
                targets = [
                    place if any(c in place for c in "*?") else place.rstrip("/\\") + "/" + (only[1] if only else "*")
                ]
        recursive = name in ("rimraf",) or any(re.match(r"-\w*[rR]|--recursive|/s$", f) for f in flags)
        for target in targets[:500]:
            path, kind = self.locate(target)
            paths = self.real(target, path, kind)
            if recursive and (
                (path is None and re.match(rf"{UNKNOWN}[/\\]\*?$", target))
                or (self.now is None and target in ("*", "./*") and self.place != "remote")
            ):
                self.add("deletes everything in a folder that can't be known from here")
            elif name == "shred":
                self.add(DISK if target.startswith("/dev/") else None if self.stays(target) else OUTSIDE, paths)
            elif (
                path
                and self.place == "here"
                and (path.name == ".git" or (path.parent.name == ".git" and path.name in ("objects", "refs")))
                and recursive
            ):
                self.add("deletes the history of the project", [path])
            elif not self.stays(target, recursive) and (recursive or kind in ("glob", "some")):
                self.add(OUTSIDE, paths, [target] if self.place != "here" else [])
            else:
                self.add(None, paths)

    def find(self, args: list[str]) -> None:
        text = " ".join(args)
        places = []
        for a in args:
            if a.startswith(("-", "(", "!")):
                break
            places.append(a)
        if not re.search(r"(^| )-delete\b|-(exec|execdir|ok)\s+(sudo\s+)?(\S*/)?(rm|truncate|shred|unlink)\b", text):
            return
        for place in places or ["."]:
            path, _ = self.locate(place)
            narrow = re.search(r"-i?(name|path|regex)\s", text)
            if path and os.path.normcase(path) == os.path.normcase(self.home):
                if not narrow and "-empty" not in text:
                    self.add(OUTSIDE, [path])
            elif not self.stays(place.rstrip("/") + "/" + UNKNOWN) and not CHEAP.search(text):
                self.add(OUTSIDE, [path] if self.place == "here" else [])
            elif path and self.place == "here" and not narrow:
                self.add(None, [path])

    def git(self, args: list[str]) -> None:
        where = self.now
        while args and args[0].startswith("-"):
            if args[0] == "-C" and len(args) > 1:
                where = self.locate(args[1])[0]
            args = args[2:] if args[0] in ("-C", "-c", "--git-dir", "--work-tree") else args[1:]
        if not args:
            return
        verb, rest = args[0], args[1:]
        flags, others = (
            [a for a in rest if a.startswith("-")],
            [
                a
                for k, a in enumerate(rest)
                if not a.startswith("-")
                and not (
                    k
                    and verb != "push"
                    and rest[k - 1] in ("-s", "--source", "-e", "--exclude", "-b", "-B", "--pathspec-from-file")
                )
            ],
        )
        if verb == "push":
            forced = [f for f in flags if re.fullmatch(r"--force|--mirror|--delete|--prune|-[a-zA-Z]*[fd][a-zA-Z]*", f)]
            if (forced or any(re.match(r"\+\w|:\w", o) for o in others[1:])) and not {"-n", "--dry-run"} & set(flags):
                self.add(HISTORY, names=["push"])
        elif verb in ("filter-branch", "filter-repo"):
            self.add("rewrites the history of the project")
        elif verb == "stash" and others[:1] == ["clear"]:
            self.add(UNCOMMITTED, names=["every stash"])
        elif verb == "reflog" and others[:1] == ["expire"] and "--expire=now" in flags:
            self.add("deletes the way back to older versions")
        elif verb == "update-ref" and "-d" in flags:
            self.add("deletes the history of the project")
        elif self.place == "here":
            named = (
                [o for o in others if re.search(r"[*?\[]|^:|^\.\.?(/|$)", o) or (where and self.exists(where / o))]
                if verb == "checkout" and not {"-b", "-B"} & set(flags)
                else []
            )
            kind = {
                "reset": "tracked" if "--hard" in flags else "",
                "clean": "new"
                if any(re.match(r"-\w*f|--f", f) for f in flags)
                and not any(re.match(r"-\w*n|--dry-run", f) for f in flags)
                else "",
                "rm": "tracked"
                if any(re.match(r"-\w*f|--force", f) for f in flags) and "--cached" not in flags
                else "",
                "checkout": "tracked" if "--" in rest or named or "-f" in flags or "--force" in flags else "",
                "switch": "tracked" if {"-f", "--force", "--discard-changes"} & set(flags) else "",
                "restore": "tracked"
                if "--staged" not in flags and "-S" not in flags or "--worktree" in flags or "-W" in flags
                else "",
            }.get(verb)
            if not kind:
                return
            only = (
                rest[rest.index("--") + 1 :]
                if "--" in rest
                else named
                if named
                else others
                if verb in ("restore", "clean", "rm")
                else []
            )
            if any(re.search(r"[*?\[]|^:", o) for o in only):
                only = []  # a pattern: any changed file may be meant
            ignored = verb == "clean" and any(re.match(r"-\w*[xX]", f) for f in flags)
            changed = self.changed(where, kind, ignored, only) if where else None
            # git is missing or too slow: better to ask than to guess
            if changed is None and where and self.exists(self.home / ".git"):
                return self.add(UNCOMMITTED)
            if changed is None:  # not a repository we can look into
                changed = (
                    [where]
                    if where and os.path.normcase(where) != os.path.normcase(self.home) and not self.stays(str(where))
                    else []
                )
            if changed:
                self.add(UNCOMMITTED, changed)

    def database(self, name: str, args: list[str], command: Command) -> None:
        if ":memory:" in args:
            return
        texts, k = [], 0
        while k < len(args):
            a = args[k]
            if re.fullmatch(r"-(f|i)|--file|--input-file", a) and args[k + 1 :]:
                texts.append(self.file(args[k + 1]) or "")
                k += 1
            elif m := re.match(r"--(?:file|input-file)=(.+)", a):
                texts.append(self.file(m[1]) or "")
            elif m := re.match(r"--(?:command|execute|eval|query|cql)=(.+)", a, re.S):
                texts.append(m[1])
            elif a in ("-c", "-e", "-q", "-Q", "--command", "--execute", "--eval", "--query") and args[k + 1 :]:
                texts.append(args[k + 1])
                k += 1
            elif re.match(r"-[ce][^-\s]*\s*(drop|truncate|delete|update)\b", a, re.I):
                texts.append(a[2:])
            elif re.search(r"\s", a) or name in ("redis-cli", "valkey-cli"):
                texts.append(a)
            k += 1
        if name in ("redis-cli", "valkey-cli"):
            words = [
                a
                for k, a in enumerate(args)
                if not a.startswith("-") and not (k and re.fullmatch(r"-[hpanu]|--user|--pass", args[k - 1]))
            ]
            if (words and words[0].lower() in ("flushall", "flushdb")) or re.match(
                r"\s*flush(all|db)\b", self.piped(command) or "", re.I
            ):
                self.add(DATABASE, names=["every key"])
            return
        text = ";\n".join(filter(None, [*texts, self.piped(command)]))
        if name in ("mongosh", "mongo"):
            if re.search(r"\bdropDatabase\s*\(|\.drop\s*\(|\bdeleteMany\s*\(\s*\{\s*\}|\.remove\s*\(\s*\{\s*\}", text):
                self.add(DATABASE)
            return
        text = re.sub(r"^\s*\\.*$", "", text, flags=re.M)  # psql's own commands
        if names := sql(text):
            self.add(DATABASE, names=names)

    def code(self, text: str, python: bool) -> None:
        if self.depth >= DEEPEST or not text.strip():
            return
        if python:
            try:
                return self.python(text)
            except (SyntaxError, ValueError, RecursionError):
                pass
        names = {
            m[1]: m[2] or m[3] or m[4] or ""
            for m in re.finditer(r"\b(?:const|let|var|my)?\s*[$]?([A-Za-z_]\w*)\s*=\s*" + JS_STRING, text)
        }
        for m in JS_DELETES.finditer(text):
            base, literal = m[1] or "", next((g for g in m.groups()[1:] if g is not None), None)
            if re.search(r"home|HOME", base):
                target = "~/" + (literal or "").lstrip("/")
            elif base and literal is None:
                target = names.get(base.lstrip("$"), "")
            else:
                target = literal if not base and literal else ""
            if target:
                self.remove("rm", ["-r", re.sub(r"\$\{[^}]*\}", UNKNOWN, target)], Command())
        for m in JS_RUNS.finditer(text):
            line = m[1] or m[2] or m[3] or ""
            self.inside(
                line + " " + " ".join("'" + (a[0] or a[1] or a[2]) + "'" for a in re.findall(JS_STRING, m[4] or "")),
                False,
            )
        if ":memory:" not in text:
            for m in JS_SQL.finditer(text):
                if names_ := sql(m[1] or m[2] or m[3] or ""):
                    self.add(DATABASE, names=names_)
        for m in JS_CALLS.finditer(text):
            url = m[1] or m[2] or m[3] or ""
            if ("delete(" in m[0][:20] or re.search(r"method\s*:\s*['\"]DELETE", m[4], re.I)) and not LOCAL.match(url):
                self.add(SERVICE, names=[url])

    def python(self, text: str) -> None:
        import ast
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
        names: dict = {}

        def value(node, deep=0) -> str | None:
            """A path or text, as far as it can be read off the code."""
            if deep > 20:
                return None
            if isinstance(node, ast.Constant):
                return node.value if isinstance(node.value, str) else None
            if isinstance(node, ast.Name):
                return names.get(node.id)
            if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
                return "\n".join(filter(None, (value(e, deep + 1) for e in node.elts[:50]))) or None
            if isinstance(node, ast.JoinedStr):
                return "".join(
                    (value(v.value, deep + 1) or UNKNOWN) if isinstance(v, ast.FormattedValue) else str(v.value)
                    for v in node.values
                )
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
                left, right = value(node.left, deep + 1), value(node.right, deep + 1)
                return (
                    None if left is None else left + ("/" if isinstance(node.op, ast.Div) else "") + (right or UNKNOWN)
                )
            if isinstance(node, ast.Call):
                called = ast.unparse(node.func)
                last = called.rpartition(".")[2]
                if called.endswith("Path.home"):
                    return "~"
                if last in (
                    "expanduser",
                    "abspath",
                    "realpath",
                    "normpath",
                    "Path",
                    "PurePath",
                    "str",
                    "resolve",
                    "glob",
                    "iglob",
                    "rglob",
                    "iterdir",
                    "listdir",
                    "walk",
                    "scandir",
                    "sorted",
                    "list",
                    "fspath",
                    "absolute",
                ):
                    on_itself = (
                        last in ("expanduser", "resolve", "glob", "rglob", "iterdir", "absolute")
                        and isinstance(node.func, ast.Attribute)
                        and not re.match(r"(os|glob)\b", called)
                    )
                    base = (
                        value(node.func.value if on_itself else node.args[0], deep + 1)
                        if on_itself or node.args
                        else None
                    )
                    if on_itself and last in ("glob", "rglob") and base is not None:
                        return base + "/" + (value(node.args[0], deep + 1) or UNKNOWN if node.args else "*")
                    return (
                        base
                        if base is None
                        or last not in ("iterdir", "listdir", "walk", "scandir", "rglob")
                        and not (on_itself and last == "glob")
                        else base + "/*"
                    )
                if last == "join" and node.args and "path" in called:
                    parts = [value(a, deep + 1) for a in node.args]
                    return None if parts[0] is None else "/".join(p or UNKNOWN for p in parts)
                if (
                    called in ("os.getenv", "os.environ.get")
                    and node.args
                    and value(node.args[0]) in ("HOME", "USERPROFILE")
                ):
                    return "~"
                if last in ("mkdtemp", "gettempdir"):
                    return tempfile.gettempdir() + "/x"
            if (
                isinstance(node, ast.Subscript)
                and ast.unparse(node.value) == "os.environ"
                and value(node.slice) in ("HOME", "USERPROFILE")
            ):
                return "~"
            return None

        for node in ast.walk(tree):
            targets, source = (
                (node.targets, node.value)
                if isinstance(node, ast.Assign)
                else ([node.target], node.iter)
                if isinstance(node, (ast.For, ast.comprehension))
                else ([], None)
            )
            for target in targets:
                if isinstance(target, ast.Name) and (v := value(source)) is not None:
                    names[target.id] = v
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called = ast.unparse(node.func)[-60:]
            last, first = called.rpartition(".")[2], node.args[0] if node.args else None
            if last == "rmtree" or called in ("os.remove", "os.unlink", "os.removedirs", "send2trash"):
                if (target := value(first)) is not None:
                    self.remove(
                        "rm", ["-r", *target.split("\n")] if last == "rmtree" else target.split("\n"), Command()
                    )
            elif (
                last in ("unlink", "rmdir")
                and isinstance(node.func, ast.Attribute)
                and (target := value(node.func.value)) is not None
            ):
                self.remove("rm", [target], Command())
            elif called in ("os.system", "os.popen") or (
                last in ("run", "call", "check_call", "check_output", "Popen", "getoutput")
                and re.match(r"(subprocess|sp)\b", called)
            ):
                if isinstance(first, (ast.List, ast.Tuple)):
                    self.program([value(e) or UNKNOWN for e in first.elts], Command())
                elif line := value(first):
                    self.inside(line, False)
            elif (
                last in ("execute", "executescript", "executemany", "raw", "text", "read_sql")
                and ":memory:" not in text
                and (line := value(first))
            ):
                if found := sql(line):
                    self.add(DATABASE, names=found)
            elif (
                re.fullmatch(r"(requests|httpx|session|client|s)\.delete", called)
                and (url := value(first))
                and "://" in url
                and not LOCAL.match(url)
            ):
                self.add(SERVICE, names=[url])
