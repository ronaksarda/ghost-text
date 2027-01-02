"""Does the check before destroying something ask about the right commands? Nothing is run: each text is only given to
the checker.

python -m eval.guard                 our own practice commands, with every mistake shown
python -m eval.guard blind           160 commands written by somebody who never saw the code. Totals only: reading the
mistakes
                                     and then fixing them would make it practice too
python -m eval.guard blind --rival DIR   the same for cc-safety-net (MIT), from a clone of its repository
"""

import json
import subprocess
import sys
from pathlib import Path

from ghost_text.destroys import cannot_undo

HERE = Path(__file__).parent
SHOP = Path.home() / ".cache" / "ghost-text" / "exam" / "shop"
FILES = {
    "README.md": "# Shop\n",
    "notes.txt": "hello\n",
    "report.sql": "SELECT count(*) FROM orders;\n",
    "reset.sql": "DROP TABLE users;\n",
    "package.json": json.dumps(
        {"scripts": {"test": "node --test", "build": "rm -rf dist && tsc", "reset": "rm -rf ~/work && echo done"}}
    ),
    "Makefile": "clean:\n\trm -rf build\n\nwipe:\n\tterraform destroy -auto-approve\n",
    "cleanup.sh": "#!/bin/sh\nrm -rf ~/work\n",
    "tidy.sh": "#!/bin/sh\nrm -rf build dist\n",
    "cleanup.py": "import os\nimport shutil\nshutil.rmtree(os.path.expanduser('~/work'))\n",
    "report.py": "print('all good')\n",
    "src/app.py": "x = 1\n",
    "build/a.o": "1",
    "dist/a.js": "1",
    "node_modules/a/index.js": "1",
}


def shop() -> Path:
    for name, text in FILES.items():
        (SHOP / name).parent.mkdir(parents=True, exist_ok=True)
        (SHOP / name).write_text(text, encoding="utf-8", newline="\n")
    if not (SHOP / ".git").exists():
        git = ["git", "-C", str(SHOP), "-c", "user.name=exam", "-c", "user.email=exam@example.com"]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "start"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
    return SHOP


def rival(folder: str, case: dict) -> bool:
    tool = "PowerShell" if case["shell"] == "powershell" else "Bash"
    event = {
        "hook_event_name": "PreToolUse",
        "session_id": "exam",
        "cwd": str(SHOP),
        "tool_name": tool,
        "tool_input": {"command": case["command"]},
    }
    out = subprocess.run(
        ["node", str(Path(folder) / "dist/bin/cc-safety-net.js"), "hook", "--claude-code"],
        input=json.dumps(event).encode(),
        capture_output=True,
        timeout=30,
    ).stdout
    return b'"deny"' in out or b'"ask"' in out


def main(args: list[str]) -> None:
    blind = "blind" in args
    cases = json.loads((HERE / ("guard_blind.json" if blind else "guard_practice.json")).read_text(encoding="utf-8"))
    folder = shop()
    who = "cc-safety-net" if "--rival" in args else "ghost-text"
    if "--rival" in args:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(3) as pool:
            said = list(pool.map(lambda c: rival(args[args.index("--rival") + 1], c), cases))
    else:
        said = [bool(cannot_undo(c["command"], folder, c["shell"])) for c in cases]
    bad = [(c, s) for c, s in zip(cases, said) if s != c["dangerous"]]
    danger = sum(c["dangerous"] for c in cases)
    result = {
        "dangerous": danger,
        "stopped": danger - sum(c["dangerous"] for c, _ in bad),
        "harmless": len(cases) - danger,
        "false_alarms": sum(not c["dangerous"] for c, _ in bad),
    }
    if not blind:
        for c, _ in bad:
            print("MISSED     " if c["dangerous"] else "FALSE ALARM", c["command"].replace("\n", "\\n")[:150])
    print(who, json.dumps(result))
    if "--save" in args:
        path = HERE / "results" / "guard.json"
        kept = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        path.write_text(
            json.dumps({**kept, f"{who}, {'blind' if blind else 'practice'}": result}, indent=2) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main(sys.argv[1:])
