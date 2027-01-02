"""Does Ghost Text help the agent do its work? Real Claude Code does 20 small jobs with and without it, graded by tests
it never sees.

python -m eval.drive try       3 jobs, once each way: what does it cost? (real money or your plan's allowance)
python -m eval.drive all       20 jobs, 3 times each way, in mixed order. Runs that are done are not repeated, so it can
be stopped
python -m eval.drive report    add up eval/results/drive.json

It has its own Claude folder and its own home folder under ~/.cache/ghost-text/drive, so your real Claude login and
settings are not touched.
It needs a sign-in of its own: ANTHROPIC_API_KEY, CLAUDE_CODE_OAUTH_TOKEN, or `claude auth login` in that folder (it
prints the command).
"""

import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

from eval.drive_jobs import JOBS
from ghost_text.nudge import CODE, is_test

ROOT = Path(__file__).parent.parent
HOME = Path.home() / ".cache" / "ghost-text" / "drive"
OUT = ROOT / "eval" / "results" / "drive.json"
RAW = ROOT / "eval" / "raw" / "drive"  # git-ignored: what each agent did
MODEL, EFFORT = "claude-opus-5-6", "medium"
TRY = ("discount", "needs_setup", "limit")  # Python, a project that needs a step first, and Node
ARMS, TIMES = ("without", "with"), 3
# per run. Checked afterwards: --max-budget-usd tells the agent its budget after every call
MOST_SECONDS, MOST_USD = 900, 3
KEEP = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "PROGRAMFILES",
    "PROGRAMDATA",
    "LANG",
    "SHELL",
    "NUMBER_OF_PROCESSORS",
    # the agent sees no other key of yours
    "CLAUDE_CODE_GIT_BASH_PATH",
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_OAUTH_TOKEN",
)
MAY = [
    f"Bash({c}:*)"
    for c in (
        "python",
        "python3",
        "py",
        "node",
        "npm test",
        "npm run",
        "ls",
        "cat",
        "head",
        "tail",
        "grep",
        "rg",
        "wc",
        "pwd",
        "cd",
        "echo",
        "mkdir",
        "git status",
        "git diff",
        "git log",
    )
]


def program() -> str:
    return os.environ.get("CLAUDE_CODE_EXECPATH") or shutil.which("claude") or sys.exit("Claude Code is not installed")


def environment() -> dict:
    (HOME / "home").mkdir(parents=True, exist_ok=True)
    (HOME / "claude").mkdir(exist_ok=True)
    return {k: v for k, v in os.environ.items() if k.upper() in KEEP} | {
        "HOME": str(HOME / "home"),
        "USERPROFILE": str(HOME / "home"),
        "CLAUDE_CONFIG_DIR": str(HOME / "claude"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }


def signed_in(env: dict) -> bool:
    out = subprocess.run([program(), "auth", "status"], env=env, capture_output=True, timeout=60)
    return bool(
        env.get("ANTHROPIC_API_KEY")
        or env.get("CLAUDE_CODE_OAUTH_TOKEN")
        or json.loads(out.stdout or b"{}").get("loggedIn")
    )


def put(folder: Path, files: dict) -> None:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")


def prepare(name: str, folder: Path) -> None:
    put(folder, JOBS[name]["files"])
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run(
            ["git", "-c", "user.name=drive", "-c", "user.email=drive@example.com", "-c", "core.autocrlf=false", *args],
            cwd=folder,
            check=True,
            capture_output=True,
        )


def grade(name: str, folder: Path) -> bool:
    """The hidden tests, put there only now."""
    put(folder, JOBS[name]["hidden"])
    (test,) = JOBS[name]["hidden"]
    command = [sys.executable, "-B", "-m", "unittest", test[:-3]] if test.endswith(".py") else ["node", "--test", test]
    try:
        return subprocess.run(command, cwd=folder, capture_output=True, timeout=60, env=environment()).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def snapshot() -> Path:
    """The plugin as it is now, so that work on it during a long run changes nothing."""
    to = HOME / f"plugin-{time.time_ns()}"
    for part in (".claude-plugin", "hooks", "commands", "ghost_text"):
        shutil.copytree(ROOT / part, to / part, ignore=shutil.ignore_patterns("__pycache__"))
    return to


def what_it_did(events: list[dict]) -> dict:
    """Did it stop with code that it never tested? Counted the same way in both arms, from the record of the run."""
    untested, edits, tests = False, 0, 0
    for e in events:
        for block in (e.get("message") or {}).get("content") or [] if e.get("type") == "assistant" else []:
            args = block.get("input") or {} if isinstance(block, dict) and block.get("type") == "tool_use" else {}
            if Path(str(args.get("file_path", ""))).suffix in CODE and block["name"] in ("Edit", "Write"):
                untested, edits = True, edits + 1
            elif is_test(str(args.get("command", ""))):
                untested, tests = False, tests + 1
    return {"edits": edits, "tests": tests, "stopped_untested": untested}


def one(name: str, arm: str, k: int, plugin: Path, env: dict) -> dict:
    folder = HOME / "runs" / f"{name}-{arm}-{k}-{time.time_ns()}"
    prepare(name, folder)
    command = [
        program(),
        "-p",
        JOBS[name]["ask"],
        "--model",
        MODEL,
        "--effort",
        EFFORT,
        "--output-format",
        "stream-json",
        "--verbose",
        "--strict-mcp-config",
        "--setting-sources",
        "user",
        "--tools",
        "Bash,Read,Edit,Write,Grep,Glob",
        "--permission-mode",
        "acceptEdits",
        "--allowedTools",
        *MAY,
        *(["--plugin-dir", str(plugin)] if arm == "with" else []),
    ]
    started = time.monotonic()
    try:
        out = subprocess.run(
            command, cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=MOST_SECONDS
        ).stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout or b""
    seconds = round(time.monotonic() - started)
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / f"{folder.name}.jsonl").write_bytes(out)
    events = []
    for line in out.decode("utf-8", "replace").splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass  # cut off in the middle
    end = next((e for e in reversed(events) if e.get("type") == "result"), {})
    used = list((end.get("modelUsage") or {}).values())
    told = [
        json.loads(x)["what"]
        for log in (HOME / "claude").rglob("timeline.jsonl")
        for x in log.read_text(encoding="utf-8").splitlines()
        if folder.name in x and '"told"' in x
    ]
    return {
        "job": name,
        "arm": arm,
        "k": k,
        "right": grade(name, folder),
        "finished": bool(end) and not end.get("is_error"),
        "why": end.get("subtype", "no result"),
        **{
            ours: sum(u.get(theirs, 0) for u in used)
            for ours, theirs in (
                ("input", "inputTokens"),
                ("output", "outputTokens"),
                ("cache_read", "cacheReadInputTokens"),
                ("cache_write", "cacheCreationInputTokens"),
            )
        },
        "usd": end.get("total_cost_usd"),
        "calls": end.get("num_turns"),
        "seconds": seconds,
        "denied": len(end.get("permission_denials") or []),
        "told": told,
        **what_it_did(events),
    }


def report(rows: list[dict]) -> dict:
    out = {}
    for arm in ARMS:
        mine = [r for r in rows if r["arm"] == arm and r["finished"]]
        if mine:
            mean = lambda key: round(sum(r[key] or 0 for r in mine) / len(mine), 4)
            out[arm] = {
                "runs": len(mine),
                "right": sum(r["right"] for r in mine),
                "stopped_untested": sum(r["stopped_untested"] for r in mine),
                "told_not_done": sum("not done" in r["told"] for r in mine),
                "told_stuck": sum("stuck" in r["told"] for r in mine),
                **{
                    key: mean(key)
                    for key in ("usd", "input", "output", "cache_read", "cache_write", "calls", "seconds")
                },
            }
    out["not_finished"] = sum(not r["finished"] for r in rows)
    return out


def main(args: list[str]) -> None:
    how = args[0] if args else ""
    if how not in ("try", "all", "report"):
        sys.exit(__doc__)
    saved = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"runs": []}
    if how != "report":
        env = environment()
        if not signed_in(env):
            sys.exit(
                f"The test needs a sign-in of its own. In PowerShell:\n  $env:CLAUDE_CONFIG_DIR = '{HOME / 'claude'}'; & '{program()}' auth login"
            )
        version = subprocess.run([program(), "--version"], env=env, capture_output=True, text=True).stdout.split()[0]
        setup = {"model": MODEL, "effort": EFFORT, "claude_code": version}
        if saved["runs"] and saved.get("setup") != setup:
            sys.exit(
                f"{OUT.name} was made with {saved.get('setup')}, not {setup}. Move it away first: the two can't be added up"
            )
        saved["setup"] = setup
        plan = [
            (k, name, arm)
            for k in range(1 if how == "try" else TIMES)
            for name in (TRY if how == "try" else JOBS)
            for arm in ARMS
        ]
        random.Random(7).shuffle(plan)
        plan.sort(key=lambda p: p[0])  # mixed inside each round
        done = {(r["k"], r["job"], r["arm"]) for r in saved["runs"] if r["finished"]}
        saved["runs"] = [r for r in saved["runs"] if r["finished"]]
        plugin = snapshot()
        for k, name, arm in plan:
            if (k, name, arm) in done:
                continue
            row = one(name, arm, k, plugin, env)
            saved["runs"].append(row)
            OUT.write_text(json.dumps({**saved, "summary": report(saved["runs"])}, indent=1) + "\n", encoding="utf-8")
            print(json.dumps(row), flush=True)
            if (row["usd"] or 0) > MOST_USD:
                sys.exit(f"stopped: this run cost more than ${MOST_USD}")
            # no sign-in, no allowance left: the next one would fail too
            if not row["finished"] and row["why"] in ("success", "no result"):
                sys.exit(
                    "stopped: Claude Code did not finish this run. What it said is in eval/raw/drive. Start again to go on"
                )
    print(json.dumps(report(saved["runs"]), indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
