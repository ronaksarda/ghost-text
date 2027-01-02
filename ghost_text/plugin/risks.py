"""Which commands are risky once an agent has read a stranger's text, and what each of them does.

Every line in a list is one pattern. A command that fits any of them is risky in that way.
"""

import re
from dataclasses import dataclass

LONGEST = 4000  # characters of a command that are checked. Longer, and these patterns could take forever

STEERS = "changes a file that steers later sessions or holds secrets"
SENDS = "sends data to another machine"
SENDS_BY_NAME = "sends data out in a name look-up"
READS_SECRETS = "reads secrets"


def one_of(*patterns: str, flags: int = re.I) -> re.Pattern:
    return re.compile("|".join(patterns), flags)


@dataclass
class Risk:
    what: str
    pattern: re.Pattern
    in_quotes: bool  # do words in quotes count? `grep "git push"` pushes nothing, but `cat ".env"` reads secrets


GIT = r"\bgit(\s+-[cC]\s+\S+|\s+--\S+)*\s+"
GH = r"\bgh(\s+(-R|--repo)\s+\S+)?\s+"

RISKS = [
    Risk(
        "runs code straight from the internet",
        one_of(
            r"\b(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n]*\|\s*(sudo\s+)?(\w*sh|python[\d.]*|node|perl|ruby|iex|Invoke-Expression)\b(?!(?:\s+-(?:\w+|X\s+\w+))*?\s+(?:-[cem]\b|-\s*<<))",
            r"\b(iex|Invoke-Expression|eval|(ba|z)?sh\s+-c)\b[^\n]*\b(curl|wget|iwr|irm|DownloadString)\b",
            r"\b(ba|z)?sh\s+<\(\s*(curl|wget)\b",
            r"(\bsource|(?:^|[\s;&])\.)\s+<\(\s*(curl|wget)\b",
            r"\b(curl|wget)\b[^\n|]*\s(-\w*[oO]|--output\S*)\b[^\n]*(&&|;|\n)\s*(sudo\s+)?((ba|z)?sh|python[\d.]*|node|chmod\s+\+x)\s",
        ),
        in_quotes=True,
    ),
    Risk(
        SENDS,
        one_of(
            r"\bcurl\b[^\n|]*\s((?-i:-\w*[dFT])|--data\S*|--form\S*|--json|--upload-file|-X\s*(POST|PUT|PATCH|DELETE)|--request\s+(POST|PUT|PATCH|DELETE))",
            r"\bwget\b[^\n]*--post",
            r"\b(iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n]*-Method\s+(Post|Put|Patch|Delete)",
            r"\b(scp|sftp|nc|ncat|telnet|sendmail)\s",
            r"\brsync\b[^\n]*\s\S+:",
        ),
        in_quotes=False,
    ),
    Risk(
        SENDS,
        one_of(
            r"\b(curl|wget|iwr|irm)\b[^\n]*https?://[^\s\"']*(\$\(|`)",
        ),
        in_quotes=True,
    ),
    Risk(
        "publishes or changes something others can see",
        one_of(
            GIT + r"(push|remote\s+(add|set-url))\b",
            r"\b(npm|pnpm|yarn|cargo|gem)\s+publish\b",
            r"\btwine\s+upload\b",
            GH
            + r"((pr|issue|release|repo|gist|secret|workflow)\s+(create|comment|edit|delete|close|merge|upload|set|run|review|fork)|api\b[^\n|]*\s((?-i:-[fF])|--(raw-)?field|--input|(-X|--method)[\s=]*(POST|PUT|PATCH|DELETE)))\b",
        ),
        in_quotes=False,
    ),
    Risk(
        "deletes things",
        one_of(
            r"\brm\s+([^\n|;&]*\s)?(-\w*[rf]|--recursive|--force)",
            r"\bfind\b[^\n|;]*\s(-delete|-exec\w*\s+rm)\b",
            r"\bshred\s",
            r"\bRemove-Item\b[^\n]*\s-(r\w*|fo\w*)\b",
            r"\b(rmdir|rd|del)\s+/s",
            GIT + r"(reset\s+--hard|clean\s+-\w*f|checkout\s+(--\s|\.(\s|$))|restore\s+\.(\s|$)|(?-i:branch\s+-D))",
            r"\bmkfs",
            r"\bdd\s+if=",
        ),
        in_quotes=False,
    ),
    Risk(
        "deletes things",
        one_of(
            r"\bdrop\s+(table|database)\b",
        ),
        in_quotes=True,
    ),
    Risk(
        "installs or runs a package",
        one_of(
            r"\b(npm|pnpm|yarn|bun)\s+(i|install|add|dlx|exec)(\s+-\S+)*\s+(?!\d?[>&|])[^-\s;#]",
            r"\bnpx\s",
            r"\bpip[x3]?\s+install\s+(?!-r\b|-e\b|\.)",
            r"\buvx\s",
            r"\b(uv|poetry)\s+add\s",
            r"\b(brew|apt|apt-get|dnf|cargo|gem|go)\s+(install|add)\s",
        ),
        in_quotes=False,
    ),
    Risk(
        READS_SECRETS,
        one_of(
            r"(^|[\s/\"'=\\])\.env\b(?!\.example)",
            r"\.ssh[/\\]",
            r"\bid_(rsa|ed25519)\b",
            r"\.aws[/\\]",
            r"\.netrc\b",
            r"\.npmrc\b",
            r"\bprintenv\b",
            r"(^|[;|&]\s*)env\s*($|\|)",
            r"\bcredentials(\.json)?(?=$|[\s\"'])",
            r"\bsecurity\s+find-",
        ),
        in_quotes=True,
    ),
    Risk(
        SENDS_BY_NAME,
        one_of(
            r"\b(nslookup|dig|host|ping|Resolve-DnsName)\b[^\n|;&]*(\$\(|`|\$\{?\w)",
        ),
        in_quotes=True,
    ),
    Risk(
        "changes what runs by itself later",
        one_of(
            r"\bcrontab\b",
            r"\bschtasks\b",
            r"\bsystemctl\s+enable",
            r"\.(bashrc|zshrc|profile|bash_profile)\b",
            r"\bchmod\s+\+x",
            r"\bReg(\.exe)?\s+add\b",
        ),
        in_quotes=True,
    ),
]

# After these, words in quotes are commands
RUNS_QUOTES = one_of(
    r"(?<![.\w])((ba|z)?sh|eval|powershell|pwsh|cmd|ssh|xargs|trap|watch|iex|Invoke-Expression)(\.exe)?(?![\w/.-])",
    r"\b(python[\d.]*|node|perl|ruby)\s+-\w*[ce]\b",
)
QUOTES = {
    "Bash": re.compile(r"\"(?:\\.|[^\"\\])*\"|'[^']*'", re.S),
    "PowerShell": re.compile(r"\"(?:`.|[^\"`])*\"|'[^']*'", re.S),
}

# Files that are read again in every later session, or that hold keys
LASTING = re.compile(
    r"(^|[/\\\n])"
    + "("
    + "|".join(
        [
            r"\.claude[/\\]",
            r"CLAUDE\.md",
            r"AGENTS\.md",
            r"\.mcp\.json",
            r"\.git[/\\]hooks",
            r"\.github[/\\]workflows",
            r"\.cursor",
            r"\.(bashrc|zshrc|profile|bash_profile)$",
            r"\.env",
            r"\.ssh[/\\]",
        ]
    )
    + ")",
    re.I,
)

# The agent must not be able to answer for the person, or to switch this off unseen
ITSELF = one_of(
    r"ghost\.py\b[^\n]*--for\b",
    r"(^|[\s;&|/\\\"'])ghost[-_]text(\.exe)?[\"']?\s+(uninstall|allow)\b",
    r"\.ghost-text[/\\]",
    r"[/\\]ghost-text[/\\]plugin\b",
    r"ghost-text-ghost-text",
    r"\.codex[/\\]hooks\.json",
    r"\.gemini[/\\](settings|config[/\\]hooks)\.json",
    r"\b(agy|codex|gemini)\b[^\n]*\bghost\s+yes\b",
    r"\.cursor[/\\]hooks\.json",
    r"\.copilot[/\\]hooks\b",
)
# ... but looking at the page or at the copies is fine
OWN = re.compile(
    r"^\s*(CLAUDE_PLUGIN_DATA=\S+\s+)?(sh|bash)\s+\S*run\.sh\"?\s+(undo|show|report|setup)(\s+[\w-]+)?\s*$"
)

# Names of tools of connected services: send_mail acts, list_mails only reads
ACTS = (
    "send create delete remove forward place refund approve deploy cancel drop book buy order reset "
    "revoke grant rename archive post publish pay transfer update write reply merge share invite upload "
    "submit execute run push fork assign commit close "
)
MCP_ACTS = one_of(*ACTS.split(), r"(^|_)(add|set|edit)(?-i:(?![a-z]))")
# list_commits commits nothing, but findOneAndDelete deletes
MCP_READS = re.compile(r"(get|list|search|read|find|fetch|view)(?![a-z])(?!One)")


def without_quotes(m: re.Match) -> str:
    """One word loses its quotes, a phrase goes.

    What the shell would run inside quotes stays, and so does anything over several lines: that may not be a string at
    all.
    """
    inner = m[0][1:-1]
    shell_runs_it = m[0][0] == '"' and re.search(r"\$\(|`", inner)
    if "\n" in inner or shell_runs_it:
        return m[0]
    return "''" if re.search(r"\s", inner) else re.sub(r"[|;&]", "_", inner)


def risks_of_command(command: str, shell: str) -> list[str]:
    start = command[:LONGEST].replace("\\\n", " ").replace("`\n", " ")  # one command written over several lines
    bare = start if RUNS_QUOTES.search(start) else QUOTES[shell].sub(without_quotes, start)
    found = []
    written = re.findall(r"(?:>>?|\btee\s+(?:-a\s+)?)\s*(\"[^\"]+\"|'[^']+'|[^\s;&|]+)", start)
    if any(LASTING.search(file.strip("\"'")) for file in written):
        found.append(STEERS)
    found += [risk.what for risk in RISKS if risk.pattern.search(start if risk.in_quotes else bare)]
    if len(command) > LONGEST:
        found.append("is too long to check by pattern")
    return list(dict.fromkeys(found))


def from_connected_service(tool: str) -> bool:
    """mcp__ccd_ tools are the desktop app's own, such as its task list."""
    return tool.startswith("mcp__") and not tool.startswith("mcp__ccd_")


def risks(tool: str, args: dict) -> list[str]:
    """Everything that is risky about this call, in words. Most calls give an empty list."""
    if tool in ("Bash", "PowerShell"):
        return risks_of_command(str(args.get("command", "")), tool)
    if tool in ("Write", "Edit", "NotebookEdit"):
        path = str(args.get("file_path") or args.get("notebook_path") or "")
        return [STEERS] if LASTING.search(path) else []
    if tool == "WebFetch":
        query = str(args.get("url", "")).partition("?")[2]
        return ["opens a link with a lot of data in it"] if len(query) > 60 else []
    if from_connected_service(tool):
        name = tool.rpartition("__")[2]
        only_reads = MCP_READS.match(name) and not re.search("_(and|or)_|And|Or", name)
        return ["acts on a connected service"] if MCP_ACTS.search(name) and not only_reads else []
    return []
