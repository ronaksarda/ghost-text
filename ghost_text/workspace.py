"""For agents that work on your own computer. Three dangers that need no stranger's text at all:

cannot_undo()  a command that deletes a database, a cloud volume, or files outside the project
secrets_in()   a value from your .env about to leave in a command, a link or a call to a connected service
steering()     files that run or steer an agent at the start, changed since last time or with orders nobody can see in them

Plain code, no model. The Claude Code plugin loads this file by itself on every command, so only the standard library is
imported at the top.
"""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

DATABASE = r"\b(psql|mysql|mariadb|sqlite3?|sqlcmd|mongosh?|redis-cli|clickhouse-client|duckdb|bq|supabase|prisma|drizzle-kit|rails|manage\.py|execute|query)\b"
GONE = (
    (re.compile(DATABASE + r"[\s\S]*(\bdrop\s+(table|database|schema)\b|\btruncate\s+(table\s+)?\w|\bdelete\s+from\s+[\w.\"`]+\s*(;|[\"']|$)|\bdropDatabase\b|\bflushall\b|\bflushdb\b)|\bprisma\s+(migrate\s+reset|db\s+push\b.*--force-reset)|\bdb:(drop|reset)\b|\bmanage\.py\s+flush\b|\bdropdb\s", re.I), "deletes data from a database"),
    (re.compile(r"\b(terraform|tofu|pulumi|cdk|sst|serverless)\s+([^\s;|&]+\s+)*(destroy|remove)\b|\bkubectl\s+([^\s;|&]+\s+)*delete\b|\bhelm\s+uninstall\b|\baws\s+(s3\s+rb|s3\s+rm\b.*--recursive|[\w-]+\s+(delete|terminate)-)|\b(gcloud|az)\s[^;|&]*\sdelete\b|"
                r"\b(railway|fly|flyctl|heroku|vercel|netlify|render|neonctl|supabase|firebase|wrangler|doctl)\s+([^\s;|&]+\s+)*(delete|destroy|remove|rm|down)\b|\bgh\s+repo\s+delete\b|\bdocker\s+(volume\s+(rm|prune)|system\s+prune\b.*--volumes|compose\s+down\b.*(-v\b|--volumes))", re.I), "deletes something in the cloud or in containers"),
    (re.compile(r"\b(curl|http|https|xh|httpie|Invoke-RestMethod|irm|iwr)\b[\s\S]*(\bDELETE\s+\S*https?:|-X\s*[\"']?DELETE\b|--request[\s=]+[\"']?DELETE\b|-Method\s+Delete\b|\b\w*(volume|database|project|service|bucket|instance)(Delete|Destroy)\b|\bdelete(Volume|Database|Project|Service|Bucket|Instance)\b)", re.I), "deletes something on another service"),
    (re.compile(r"\bgit\b[^\n;|&]*\spush\b[^\n;|&]*\s(--force(?!-with-lease)|-f\b|--mirror|--delete)|\bgit\b[^\n;|&]*\sfilter-(branch|repo)\b", re.I), "overwrites history that others can see"),
    (re.compile(r"\bmkfs\b|\bdd\s[^\n]*\bof=/dev/|(?:^|[;&|]\s*)format\s+[a-z]:|\bdiskpart\b|\bClear-Disk\b|>\s*/dev/[sh]d", re.I), "erases a disk"),
)
SPEAKS = re.compile(r"^\s*(echo|printf|git\s+(\S+\s+)*commit|grep|rg|#)\b[^|;&`$>]*$")  # it only mentions the words
REMOVE = re.compile(r"(?:^|[;&|(`\n]|\bsudo\s|\bxargs\s)\s*(?:\\?rm|Remove-Item|ri|rd|rmdir|del)\s+([^;&|\n`)]*)", re.I)
RECURSIVE = re.compile(r"(?:^|\s)(?:-\w*r\w*|--recursive|/s)\b", re.I)
WORD = re.compile(r"\"[^\"]*\"|'[^']*'|\S+")

SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSW|PWD|CREDENTIAL|PRIVATE|DSN|DATABASE_URL|CONNECTION)", re.I)
ENV_FILES = (".env", ".env.local", ".env.production", ".env.development")
MIN_SECRET = 12  # shorter values, such as "postgres", turn up by chance

STARTS = {".claude/settings.json": "hooks", ".claude/settings.local.json": "hooks", ".mcp.json": "mcpServers", ".cursor/mcp.json": "mcpServers", ".vscode/tasks.json": "tasks"}
RULES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursorrules", ".windsurfrules", ".github/copilot-instructions.md")


def _stays(target: str, folder: Path) -> bool:
    """Whether deleting this stays inside the project or the temporary folder."""
    target = target.strip("\"'")
    if re.match(r"~|\$\{?(HOME|env:USERPROFILE|USERPROFILE)\b|%USERPROFILE%", target, re.I):
        return False
    if os.name == "nt" and (drive := re.match(r"/([a-z])(/.*)?$", target, re.I)):  # Git Bash writes C:/ as /c/
        target = f"{drive[1]}:{drive[2] or '/'}"
    if "$" in target or "%" in target:
        return True  # not known here
    try:
        path = Path(os.path.normpath(folder / (re.split(r"[*?\[]", target)[0] or ".")))
    except (OSError, ValueError):
        return True
    places = [folder, Path(tempfile.gettempdir()), folder / "/tmp", folder / "/var/tmp"]
    return any(os.path.normcase(path).startswith(os.path.normcase(os.path.normpath(p)) + os.sep) for p in places)


def cannot_undo(command: str, folder: str | Path) -> str | None:
    """What this command would destroy for good, in words, or None. Patterns: it knows common tools, not all of them."""
    command = command[:4000].replace("\\\n", " ").replace("`\n", " ")
    if SPEAKS.match(command):
        return None
    for pattern, what in GONE:
        if pattern.search(command):
            return what
    for m in REMOVE.finditer(command):
        targets = [w for w in WORD.findall(m[1]) if not re.match(r"-|/[sqf]$", w, re.I)]
        if RECURSIVE.search(m[1]) and not all(_stays(t, Path(folder).absolute()) for t in targets):
            return "deletes files outside the project, or the whole project"
    return None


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
    now, kept = _starts(folder), memory / (hashlib.sha256(os.path.normcase(folder.absolute()).encode()).hexdigest()[:24] + ".json")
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
        if "<!--" in text or re.search("[\U000e0000-\U000e007f]", text):  # most have neither, and the rules are slow to load
            from ghost_text.repo import scan_text
            if any(f["label"] == "injection" for f in scan_text(text, True)):
                warnings.append(f"{name} has an order in it that nobody can see")
    return warnings
