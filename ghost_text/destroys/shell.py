"""Reading a command the way a shell reads it: words, quotes, variables, pipes and here-documents. Nothing is run."""

import re
import time
from dataclasses import dataclass, field

LONGEST = 100_000  # characters of one command that are read
UNKNOWN = "\0"  # stands for a part of a word that can't be known without running something
ANSI = {"n": "\n", "t": "\t", "r": "\r", "'": "'", '"': '"', "\\": "\\", "e": "\x1b", "a": "\a", "b": "\b"}
NAME = re.compile(
    r"\$(?:\{([A-Za-z_]\w*)(?::?[-=]([^}]{0,300}))?[^}]{0,300}\}|(?:env:)?([A-Za-z_]\w*)|([0-9@*#?$!-]))", re.I
)


@dataclass
class Command:
    # each word is a list of parts: ("text", s), ("var", name) or ("run", command)
    words: list = field(default_factory=list)
    into: list = field(default_factory=list)  # (">" or ">>", word)
    reads: list = field(default_factory=list)  # words after <
    text: str | None = None  # a here-document
    source: "Command | None" = None  # what is piped into it
    runs: list[str] = field(default_factory=list)  # commands inside $( ), ` ` and <( )


def _closing(s: str, i: int) -> int:
    """Where the bracket that is open at i closes, quotes counted."""
    depth = 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 1
        elif c == "'":
            i = s.find("'", i + 1)
            if i < 0:
                return len(s)
        elif c == '"':
            i += 1
            while i < len(s) and s[i] != '"':
                i += 2 if s[i] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return i
        i += 1
    return len(s)


def read(s: str, powershell: bool = False, until: float = 0) -> list[Command | str]:
    """The simple commands in a command line, in order. "(" and ")" stay in between, because a cd inside them ends with
    them."""
    escape = "`" if powershell else "\\"
    out: list[Command | str] = []
    now, word, redirect, waiting, i = Command(), None, None, [], 0

    def end_word():
        nonlocal word, redirect
        if word is not None:
            if redirect == "<":
                now.reads.append(word)
            elif redirect == "<<<":
                now.text = "".join(p[1] if p[0] == "text" else UNKNOWN for p in word)
            elif redirect:
                now.into.append((redirect, word))
            else:
                now.words.append(word)
            word = redirect = None

    def end_command(piped: bool = False):
        nonlocal now, redirect
        end_word()
        last, redirect = now, None
        if now.words or now.into or now.text or now.runs:
            out.append(now)
        now = Command(source=last if piped else None)

    def dollar(i: int) -> int:
        """A $ outside single quotes: adds its part to the word and says where to go on."""
        if s.startswith("$((", i):
            end = s.find("))", i)
            word.append(("text", "0"))
            return len(s) if end < 0 else end + 2
        if s.startswith("$(", i):
            end = _closing(s, i + 2)
            word.append(("run", s[i + 2 : end]))
            now.runs.append(s[i + 2 : end])
            return end + 1
        if m := NAME.match(s, i):
            word.append(("var", m[1] or m[3] or m[4], m[2]))
            return m.end()
        word.append(("text", "$"))
        return i + 1

    while i < len(s):
        c = s[i]
        if until and c in "\n(;|&$" and time.monotonic() > until:
            raise TimeoutError
        if c == "\n":
            end_command()
            i += 1
            for command, mark, strip in waiting:
                lines = []
                while i < len(s):
                    end = s.find("\n", i)
                    end = len(s) if end < 0 else end
                    line, i = s[i:end], end + 1
                    if (line.strip() if strip else line.rstrip("\r")) == mark:
                        break
                    lines.append(line)
                command.text = "\n".join(lines)
            waiting = []
            continue
        if c.isspace():
            end_word()
        # a text over several lines
        elif (
            powershell
            and c == "@"
            and word is None
            and (here := re.compile(r"@(['\"])[ \t]*\n(.*?)\n\1@", re.S).match(s, i))
        ):
            word, i = [("text", here[2])], here.end()
            continue
        elif c == "#" and word is None:
            i = s.find("\n", i)
            if i < 0:
                break
            continue
        elif c == "'":
            end = s.find("'", i + 1)
            end = len(s) if end < 0 else end
            word = word or []
            word.append(("text", s[i + 1 : end]))
            i = end
        elif c == '"':
            word, i = word or [], i + 1
            word.append(("text", ""))
            while i < len(s) and s[i] != '"':
                if s[i] == escape and i + 1 < len(s):
                    if powershell or s[i + 1] in '"\\$`\n':
                        word.append(("text", "" if s[i + 1] == "\n" else s[i + 1]))
                    else:
                        word.append(("text", s[i : i + 2]))
                    i += 2
                elif s[i] == "$":
                    i = dollar(i)
                elif s[i] == "`" and not powershell:
                    end = s.find("`", i + 1)
                    end = len(s) if end < 0 else end
                    word.append(("run", s[i + 1 : end]))
                    now.runs.append(s[i + 1 : end])
                    i = end + 1
                else:
                    end = (
                        next((k for k in range(i, len(s)) if s[k] in '"$`\\'), len(s))
                        if not powershell
                        else next((k for k in range(i, len(s)) if s[k] in '"$`'), len(s))
                    )
                    end = max(end, i + 1)
                    word.append(("text", s[i:end]))
                    i = end
        elif s.startswith("$'", i) and not powershell:
            m = re.compile(r"((?:\\.|[^'\\])*)'?", re.S).match(s, i + 2)
            word = word or []
            word.append(
                (
                    "text",
                    re.sub(
                        r"\\(x[0-9a-fA-F]{1,2}|[0-7]{1,3}|.)",
                        lambda e: (
                            chr(int(e[1][1:], 16))
                            if e[1][0] == "x" and len(e[1]) > 1
                            else chr(int(e[1], 8) % 256)
                            if e[1][0] in "01234567"
                            else ANSI.get(e[1], e[0])
                        ),
                        m[1],
                        flags=re.S,
                    ),
                )
            )
            i = m.end()
            continue
        elif c == "$":
            word = word or []
            i = dollar(i)
            continue
        elif c == escape:
            if i + 1 < len(s) and s[i + 1] != "\n":
                word = word or []
                word.append(("text", s[i + 1]))
            i += 1
        elif c == "`":
            end = s.find("`", i + 1)
            end = len(s) if end < 0 else end
            word = word or []
            word.append(("run", s[i + 1 : end]))
            now.runs.append(s[i + 1 : end])
            i = end
        elif c in "<>" and s.startswith("(", i + 1) and not powershell:
            end = _closing(s, i + 2)
            word = word or []
            word.append(("run", s[i + 2 : end]))
            now.runs.append(s[i + 2 : end])
            i = end
        elif c in "<>" or (c == "&" and s.startswith(">", i + 1)):
            if word and all(p[0] == "text" for p in word) and "".join(p[1] for p in word).isdigit():
                word = None  # the 2 in 2>
            end_word()
            m = re.compile(r"<<<|<<-?|<>|&>>?|>>|>\||>|<").match(s, i)
            i = m.end()
            if m[0] in ("<<", "<<-"):
                if mark := re.compile(r"\s*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([^\s;&|<>()]+))").match(s, i):
                    waiting.append((now, mark[1] or mark[2] or mark[3] or "", m[0] == "<<-"))
                    i = mark.end()
            elif copy := re.compile(r"&(\d+|-)").match(s, i):
                i = copy.end()
            else:
                i += s.startswith("&", i)
                redirect = {"<<<": "<<<", "<": "<", "<>": "<"}.get(m[0], ">>" if m[0].endswith(">>") else ">")
            continue
        elif c in ";|&":
            if powershell and c == "&" and word is None and not now.words and not s.startswith("&&", i):
                i += 1  # & "C:\a program.exe"
                continue
            end_command(piped=c == "|" and not s.startswith("||", i))
            while i + 1 < len(s) and s[i + 1] in "|&;":
                i += 1
        elif c == "(" and word and word[-1][0] == "text" and word[-1][1].endswith("="):  # FILES=(a b)
            end = _closing(s, i + 1)
            inner = read(s[i + 1 : end], powershell, until)
            word.append(("list", inner[0].words if inner and isinstance(inner[0], Command) else []))
            i = end
        # ri (Join-Path a b)
        elif (
            powershell
            and c == "("
            and (now.words or word)
            and str((now.words or [word])[0][0][1]).lower() not in ("foreach", "for", "if", "while", "switch", "elseif")
        ):
            end = _closing(s, i + 1)
            word = [*(word or []), ("run", s[i + 1 : end])]
            now.runs.append(s[i + 1 : end])
            i = end
        elif c in "()":
            keep = now.source
            end_command()
            out.append(c)
            now.source = keep if c == "(" else None
        elif powershell and c in "{}":  # gci | % { ri $_ }
            keep = now.source
            end_command()
            now.source = keep
        else:
            end = re.compile(r"[^\s'\"$`\\<>;|&(){}]+" if powershell else r"[^\s'\"$`\\<>;|&()]+").match(s, i)
            piece = end[0] if end else c
            word = word or []
            word.append(("text", piece))
            i += len(piece)
            continue
        i += 1
    end_command()
    return out
