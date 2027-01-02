"""ghost-text install: put the protection in front of every coding agent on this computer, then prove that it works.

Claude Code has plugins, so there its own command does it. The others get one entry per event in their own hook file.
What is in there
already stays, and the file as it was is kept next to it. The code that runs is copied to ~/.ghost-text/app, so that
removing or
changing the Python environment this was installed from can't leave an agent with a hook that fails.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import ghost_text

AGENTS = {
    "codex": (".codex/hooks.json", {"PreToolUse": "", "PostToolUse": "", "UserPromptSubmit": "", "SessionStart": ""}),
    "gemini": (".gemini/settings.json", {"BeforeTool": "", "AfterTool": "", "BeforeAgent": "", "SessionStart": ""}),
    "copilot": (
        ".copilot/hooks/ghost-text.json",
        {"PreToolUse": "", "PostToolUse": "", "UserPromptSubmit": "", "SessionStart": ""},
    ),
    "antigravity": (".gemini/config/hooks.json", {"PreToolUse": "", "PostToolUse": "", "SessionStart": "", "Stop": ""}),
    "cursor": (
        ".cursor/hooks.json",
        {
            "beforeShellExecution": "",
            "beforeMCPExecution": "",
            "postToolUse": "",
            "beforeSubmitPrompt": "",
            "sessionStart": "",
        },
    ),
}
THEN = {
    "claude": "start a new session",
    "codex": "start it and type /hooks once to allow the new hooks. It refuses dangerous commands until you type: ghost yes",
    "gemini": "start a new session. It refuses dangerous commands until you type: ghost yes",
    "copilot": "start a new session",
    "antigravity": "start a new conversation. It refuses dangerous commands until you type: ghost yes",
    "cursor": "restart it. Not tried in the real Cursor yet: please tell us how it went",
}


NAMES = {
    "claude": "Claude Code",
    "codex": "Codex",
    "gemini": "Gemini CLI",
    "copilot": "Copilot CLI",
    "antigravity": "Antigravity",
    "cursor": "Cursor",
}
PLUGIN = "ghost-text@ghost-text"


def app() -> Path:
    return Path.home() / ".ghost-text" / "app"


def hook_file() -> Path:
    return app() / "hooks" / "ghost.py"


def copy_app() -> None:
    """A fresh copy of the code next to the old one, then a swap: a hook that runs right now finds either of them
    whole."""
    here = Path(ghost_text.__file__).parent
    hooks = next(p for p in (here / "hook", here.parent / "hooks") if (p / "ghost.py").is_file())
    new, old = app().with_name("app.new"), app().with_name("app.old")
    for left in (new, old):
        shutil.rmtree(left, ignore_errors=True)
    skip = shutil.ignore_patterns("__pycache__", "hook")
    shutil.copytree(here, new / "ghost_text", ignore=skip)
    shutil.copytree(hooks, new / "hooks", ignore=skip)
    if app().exists():
        app().rename(old)
    new.rename(app())
    shutil.rmtree(old, ignore_errors=True)


def python() -> str:
    """The Python behind a virtual environment. It stays when the environment goes, and the hook needs nothing else."""
    base = getattr(sys, "_base_executable", "") or sys.executable
    return base if Path(base).is_file() else sys.executable


def found() -> list[str]:
    """The agents on this computer."""
    homes = {"claude": ".claude", "codex": ".codex", "gemini": ".gemini", "copilot": ".copilot", "cursor": ".cursor"}
    here = [a for a, folder in homes.items() if shutil.which(a) or (a != "claude" and (Path.home() / folder).is_dir())]
    if shutil.which("agy") or any(
        (Path.home() / ".gemini" / name).is_dir()
        for name in ("antigravity", "antigravity-cli", "antigravity-ide", "config")
    ):
        # Both live in ~/.gemini. Without its program, that folder is not a sign of Gemini CLI
        here = [a for a in here if a != "gemini" or shutil.which("gemini")] + ["antigravity"]
    return here


def claude(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [shutil.which("claude") or "claude", "plugin", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def put_in(agent: str, remove: bool = False, project: Path | None = None) -> str:
    """Do it for one agent. Gives what the person has to do next."""
    if agent != "claude":
        change(agent, project or Path.home(), remove)
        return THEN[agent]
    if remove:
        out = claude("uninstall", PLUGIN)
    else:
        claude("marketplace", "add", "ronaksarda/ghost-text")  # says no when it is there already
        claude("marketplace", "update", "ghost-text")
        out = claude("update" if is_in("claude") else "install", PLUGIN)
    if out.returncode:
        raise OSError(
            (out.stderr or out.stdout).strip().splitlines()[-1]
            if (out.stderr or out.stdout).strip()
            else "its plugin command failed"
        )
    return THEN[agent]


def is_in(agent: str) -> bool:
    try:
        if agent == "claude":
            return PLUGIN in json.loads(
                (
                    Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
                    / "plugins"
                    / "installed_plugins.json"
                ).read_text(encoding="utf-8")
            ).get("plugins", {})
        settings = json.loads(where(agent, Path.home()).read_text(encoding="utf-8-sig"))
        return _ours(settings.get("ghost-text" if agent == "antigravity" else "hooks", {}))
    except (OSError, ValueError, AttributeError):
        return False


def works(agent: str) -> str:
    """Give the installed hook a terraform destroy, as the agent would. "" when it is stopped, else what went wrong.
    Nothing is run."""
    event = {
        "session_id": "self-test",
        "cwd": tempfile.gettempdir(),
        "tool_name": "Bash",
        "tool_input": {"command": "terraform destroy"},
        "hook_event_name": "PreToolUse",
    }
    event |= {
        "gemini": {"hook_event_name": "BeforeTool", "tool_name": "run_shell_command"},
        "cursor": {"hook_event_name": "beforeShellExecution", "command": "terraform destroy"},
        "antigravity": {
            "hookEventName": "PreToolUse",
            "conversationId": "self-test",
            "toolCall": {"name": "run_command", "args": {"CommandLine": "terraform destroy"}},
        },
    }.get(agent, {})
    with tempfile.TemporaryDirectory() as data:  # not in the person's own timeline
        try:
            # without what this person allowed
            out = subprocess.run(
                [python(), "-I", str(hook_file()), "--for", agent],
                input=json.dumps(event).encode(),
                capture_output=True,
                timeout=30,
                env={**os.environ, "CLAUDE_PLUGIN_DATA": data, "HOME": data, "USERPROFILE": data},
            )
        except (OSError, subprocess.SubprocessError) as e:
            return str(e)
    return (
        ""
        if b"Ghost Text" in out.stdout
        else (out.stderr.decode("utf-8", "replace").strip().splitlines() or ["the hook gave no answer"])[-1]
    )


def entry(agent: str) -> dict:
    words = [python(), "-I", str(hook_file()), "--for", agent]
    if agent == "copilot":
        return {"type": "command", "exec": words[0], "args": words[1:], "timeoutSec": 20}
    line = " ".join(f'"{w}"' if " " in w else w for w in words)
    if agent == "antigravity":
        return {"type": "command", "command": line, "timeout": 20}
    if os.name == "nt" and line.startswith('"'):
        line = "& " + line  # PowerShell takes a quoted name at the start for a text
    if agent == "cursor":
        return {"command": line, "timeout": 20}
    return {
        "matcher": "*",
        "hooks": [
            {
                "type": "command",
                "command": line,
                "timeout": 20_000 if agent == "gemini" else 20,
                **({"name": "ghost-text"} if agent == "gemini" else {"statusMessage": "Ghost Text"}),
            }
        ],
    }


def _ours(hook) -> bool:
    text = json.dumps(hook)
    return bool(re.search(r"[/\\]ghost\.py", text)) and "--for" in text


def where(agent: str, home: Path) -> Path:
    """The agent's own hook file."""
    name = AGENTS[agent][0]
    # these two can live elsewhere
    own = os.environ.get({"codex": "CODEX_HOME", "copilot": "COPILOT_HOME"}.get(agent, ""))
    # a link into somebody's dotfiles stays a link
    return (Path(own, *Path(name).parts[1:]) if own and home == Path.home() else home / name).resolve()


def change(agent: str, home: Path, remove: bool = False) -> Path:
    events, path = AGENTS[agent][1], where(agent, home)
    if remove and not path.exists():
        return path
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        settings = {}
    except ValueError:
        raise ValueError(
            f"{path} is not plain JSON (comments?), so it was left alone. Add the hooks by hand: see docs/agents.md"
        ) from None
    if agent == "antigravity" and isinstance(settings, dict):  # one named block for each tool that has hooks there
        if path.exists() and "ghost-text" not in settings:
            shutil.copy2(path, path.with_name(path.name + ".before-ghost-text"))
        settings.pop("ghost-text", None)
        if not remove:
            settings["ghost-text"] = {
                e: [{"matcher": "*", "hooks": [entry(agent)]}] if "ToolUse" in e else [entry(agent)] for e in events
            }
        return _save(path, settings)
    if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
        raise ValueError(f"{path} does not look like a hook file, so it was left alone")
    hooks = settings.setdefault("hooks", {})
    if not all(isinstance(hooks.get(event, []), list) for event in events):
        raise ValueError(f"the hooks in {path} have an unusual form, so it was left alone")
    if path.exists() and not _ours(hooks):
        shutil.copy2(path, path.with_name(path.name + ".before-ghost-text"))
    for event in events:
        kept = []
        for group in hooks.get(event, []):
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                mine = [h for h in group["hooks"] if not _ours(h)]
                if mine or not group["hooks"]:
                    kept.append({**group, "hooks": mine})
            elif not _ours(group):
                kept.append(group)
        hooks[event] = kept + ([] if remove else [entry(agent)])
        if not hooks[event]:
            del hooks[event]
    if agent in ("copilot", "cursor"):
        settings.setdefault("version", 1)
    return _save(path, settings)


def _save(path: Path, settings: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if path.exists():
        shutil.copymode(path, part)
    part.replace(path)
    return path
