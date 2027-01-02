"""Where the agents start Ghost Text: one JSON event comes in on stdin, one answer goes out on stdout.

hooks.json tells Claude Code when to call it. The work is in ghost_text/plugin:

    events.py        which event goes where
    asking.py        before a tool runs: must a person say yes first?
    cleaning.py      after a tool ran: take out orders to an AI
    hints.py         "no test since" and "stuck"
    other_agents.py  the same for Codex, Gemini CLI, Copilot CLI, Antigravity and Cursor
    helper.py        a background process that keeps the rules loaded
    store.py         what is remembered between two events
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
# installed with pip, this folder is inside the package
sys.path.insert(0, str(HERE if (HERE / "ghost_text").is_dir() else HERE.parent))

from ghost_text.plugin.events import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
