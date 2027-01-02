"""ghost-text install codex|gemini|copilot|cursor: put the same protection in front of another agent.

One entry per event goes into that agent's own hook file. What is there already stays, and the file as it was is kept next to it.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

import ghost_text

AGENTS = {
    "codex": (".codex/hooks.json", {"PreToolUse": "", "PostToolUse": "", "UserPromptSubmit": "", "SessionStart": ""}),
    "gemini": (".gemini/settings.json", {"BeforeTool": "", "AfterTool": "", "BeforeAgent": "", "SessionStart": ""}),
    "copilot": (".copilot/hooks/ghost-text.json", {"PreToolUse": "", "PostToolUse": "", "UserPromptSubmit": "", "SessionStart": ""}),
    "cursor": (".cursor/hooks.json", {"beforeShellExecution": "", "beforeMCPExecution": "", "postToolUse": "", "beforeSubmitPrompt": "", "sessionStart": ""}),
}
THEN = {
    "codex": "Start Codex and type /hooks once: it runs new hooks only after you have looked at them.\nCodex can't ask you from a hook, so a dangerous command is refused. To let it run once, type: ghost yes",
    "gemini": "Gemini CLI can't ask you from a hook, so a dangerous command is refused. To let it run once, type: ghost yes",
    "copilot": "Start a new Copilot CLI session. Dangerous commands now ask you first.",
    "cursor": "Restart Cursor. Dangerous commands should now ask you first. This one follows Cursor's documentation but has not been tried in the real program yet: please say how it went.",
}


def hook_file() -> Path:
    here = Path(ghost_text.__file__).parent
    return next(p for p in (here / "hook" / "ghost.py", here.parent / "hooks" / "ghost.py") if p.is_file())


def entry(agent: str) -> dict:
    words = [sys.executable, "-I", str(hook_file()), "--for", agent]
    if agent == "copilot":
        return {"type": "command", "exec": words[0], "args": words[1:], "timeoutSec": 20}
    line = " ".join(f'"{w}"' if " " in w else w for w in words)
    if os.name == "nt" and line.startswith('"'):
        line = "& " + line  # PowerShell takes a quoted name at the start for a text
    if agent == "cursor":
        return {"command": line, "timeout": 20}
    return {"matcher": "*", "hooks": [{"type": "command", "command": line, "timeout": 20_000 if agent == "gemini" else 20, **({"name": "ghost-text"} if agent == "gemini" else {"statusMessage": "Ghost Text"})}]}


def _ours(hook) -> bool:
    text = json.dumps(hook)
    return bool(re.search(r"[/\\]ghost\.py", text)) and "--for" in text


def change(agent: str, home: Path, remove: bool = False) -> Path:
    name, events = AGENTS[agent]
    own = os.environ.get({"codex": "CODEX_HOME", "copilot": "COPILOT_HOME"}.get(agent, ""))  # these two can live elsewhere
    path = Path(own, *Path(name).parts[1:]) if own and home == Path.home() else home / name
    path = path.resolve()  # a link into somebody's dotfiles stays a link
    if remove and not path.exists():
        return path
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        settings = {}
    except ValueError:
        raise ValueError(f"{path} is not plain JSON (comments?), so it was left alone. Add the hooks by hand: see docs/agents.md") from None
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
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if path.exists():
        shutil.copymode(path, part)
    part.replace(path)
    return path
