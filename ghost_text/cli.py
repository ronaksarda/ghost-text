"""Stops AI coding agents before they destroy something. Start with: ghost-text install"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from ghost_text import __version__, envfile

# where the same lines go for Codex, Gemini CLI, Copilot CLI and Cursor
OTHERS = Path.home() / ".cache" / "ghost-text" / "plugin" / "timeline.jsonl"
PLUGIN = Path.home() / ".claude" / "plugins" / "data" / "ghost-text-ghost-text" / "timeline.jsonl"
HOSTILE = {"haunted", "uneasy", "not_backed"}


def _text(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    if Path(path).is_dir():
        raise IsADirectoryError(f"{path} is a folder. For a folder use: ghost-text repo {path}")
    data = Path(path).read_bytes()
    # PowerShell's > writes UTF-16
    return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")


def _page(a) -> dict:
    from ghost_text.page import read_page

    if "://" not in a.target and not Path(a.target).is_file():
        raise FileNotFoundError(f"{a.target} is neither a file nor a link that starts with https://")
    page = read_page(html=_text(a.target)) if Path(a.target).is_file() else read_page(a.target, screenshot=a.screenshot)
    page.pop("reading")
    return page


def _check(a) -> dict:
    from ghost_text.check import check_text
    from ghost_text.page import visible_labeler

    return check_text(_text(a.file), a.source or a.file, visible_labeler())


def _image(a) -> dict:
    from ghost_text import image
    from ghost_text.page import visible_labeler

    if not image.ready():
        raise RuntimeError(
            'pictures need one more thing. Run: pip install "ghost-text[image] @ git+https://github.com/ronaksarda/ghost-text"'
        )
    try:
        out = image.check_image(Path(a.file).read_bytes(), a.file, visible_labeler())
    except OSError as e:
        raise OSError(
            f"{a.file} is not a picture that can be opened" if "cannot identify" in str(e) else str(e)
        ) from None
    return {**out, "judge": "on" if visible_labeler() else "off"}


def _verify(a) -> dict:
    from ghost_text.page import evidence_finder, read_page
    from ghost_text.verify import verify

    sources = [read_page(s)["clean_text"] if s.startswith(("http://", "https://")) else _text(s) for s in a.sources]
    return verify(_text(a.answer), sources, evidence_finder())


def show(out: dict) -> None:
    print(f"verdict: {out['verdict']}   judge: {out['judge']}")
    for g in [g for g in out.get("ghosts", []) if g["label"] != "benign"]:
        print(f"  [{g['label']}] {g['text'][:160]!r}  ({', '.join(g['technique'])}: {g['reason']})")
    for f in out.get("visible", []) + out.get("findings", []):
        print(f"  [{f['label']}] {f['text'][:160]!r}  ({f['where']}: {f['reason']})")
    for c in out.get("claims", []):
        print(f"  [{c['status']}] {c['claim']}" + (f"  ({c['why']})" if c["why"] else ""))
    if "clean_text" in out:
        print("\n" + out["clean_text"])


def _repo(a) -> int:
    from ghost_text.repo import scan_repo

    out = scan_repo(a.path, a.exclude)
    if a.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        for f in out["findings"]:
            # a file name must not start a new log line
            name = "".join(c if c.isprintable() else "?" for c in f["file"])
            print(f"- {name}:{f['line']}: [{f['label']}] {f['reason']}: {f['text'][:160]!r}")
        for name in out["too_big"]:
            print(f"{name}: not checked, too big")
        print(f"{len(out['findings'])} hidden instructions in {out['files']} files")
    return 1 if out["findings"] else 0


def _wrap(argv: list[str]) -> int:
    from ghost_text.guard import Guard
    from ghost_text.proxy import main as proxy

    at = argv.index("--") if "--" in argv else len(argv)
    own, command = argv[:at], argv[at + 1 :]
    p = argparse.ArgumentParser(
        prog="ghost-text wrap",
        usage="ghost-text wrap [--watch] [--log FILE] -- COMMAND ...",
        description="Clean what an MCP server sends back.",
    )
    p.add_argument("--watch", action="store_true", help="change nothing, only write to the log")
    p.add_argument("--log", help="a file for one line per answer, without its text")
    p.add_argument(
        "--accept",
        action="store_true",
        help="the server's tools or instructions have changed, and you have looked at them",
    )
    a = p.parse_args(own)
    if not command:
        p.error("put the server's own command after --")
    return proxy(command, Guard(mode="watch" if a.watch else "enforce", log=a.log), a.accept)


def _agent(a) -> int:
    from ghost_text.guard import Guard
    from ghost_text.tools import run

    def ask(d) -> bool:
        print(f"\n  The agent wants to run {d.tool}({', '.join(f'{k}={str(v)[:200]!r}' for k, v in d.args.items())})")
        for reason in d.reasons:
            print(f"    - {reason}")
        return input("  Allow? [y/N] ").strip().lower() == "y"

    try:
        print(
            "\n"
            + run(
                a.job,
                Guard(approve=ask, log=a.log, name="agent"),
                a.folder,
                a.model,
                a.url,
                say=lambda line: print(f"  -> {line}"),
            )
        )
    except OSError as e:
        raise OSError(f"no model answered at {a.url} ({e}). Start Ollama, and once: ollama pull {a.model}") from None
    return 0


def _agents(a) -> int:
    from ghost_text import install as i

    if a.command == "status":
        for agent in i.found():
            problem = i.works(agent) if i.is_in(agent) and agent != "claude" else ""
            print(
                f"  {i.NAMES[agent]:<12} "
                + (
                    f"not working: {problem}. Run: ghost-text install {agent}"
                    if problem
                    else "protected"
                    if i.is_in(agent)
                    else f"not protected. Run: ghost-text install {agent}"
                )
            )
        if not i.found():
            print("No coding agent found on this computer")
        return 0
    agents = [x.lower() for x in a.agents] or (
        [x for x in i.found() if i.is_in(x)] if a.command == "uninstall" else i.found()
    )
    if wrong := [x for x in agents if x not in i.NAMES]:
        raise ValueError(f"{wrong[0]} is not one of: {', '.join(i.NAMES)}")
    if not agents:
        print(
            "Nothing to take out"
            if a.command == "uninstall"
            else "No coding agent found on this computer. It knows Claude Code, Codex, Gemini CLI, Copilot CLI, Antigravity and Cursor"
        )
        return 0 if a.command == "uninstall" else 1
    if a.command == "install":
        i.copy_app()
    failed = 0
    for agent in agents:
        try:
            project = Path.cwd() if a.project and agent in ("codex", "gemini", "cursor") else None
            then = i.put_in(agent, a.command == "uninstall", project)
            if a.command == "install" and agent != "claude" and (problem := i.works(agent)):
                raise OSError(f"put in, but the test failed: {problem}")
            print(f"  {i.NAMES[agent]:<12} " + (f"protected. Next: {then}" if a.command == "install" else "taken out"))
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            failed += 1
            print(f"  {i.NAMES[agent]:<12} FAILED: {e}")
    if a.command == "uninstall" and not [x for x in i.found() if x != "claude" and i.is_in(x)]:
        # nobody starts it any more. The list of allowed commands and the copies stay
        shutil.rmtree(i.app(), ignore_errors=True)
    if a.command == "install" and failed < len(agents):
        print(
            '\nTry it, nothing is run:   ghost-text try "terraform destroy"\nWatch your agent work:    ghost-text show\nGet deleted files back:   ghost-text undo'
        )
    return 1 if failed else 0


def _try(a) -> int:
    from ghost_text import destroys

    what = destroys.cannot_undo(a.line, ".")
    lost = destroys.would_lose(a.line, ".")
    if not what:
        print(
            "It would run without a question."
            + (f"\nIt takes away {lost}. A copy would be kept, so ghost-text undo brings it back." if lost else "")
        )
        return 0
    if destroys.allowed(a.line):
        print(f"It {what}, but you allowed it. It would run without a question.")
        return 0
    print(
        f"It would stop and ask you first.\n  Why: it {what}"
        + (f"\n  You would lose: {lost}" if lost else "")
        + f"\nNothing was run. To never be asked about it again: ghost-text allow {json.dumps(a.line)}"
    )
    return 1


def _allow(a) -> int:
    from ghost_text.destroys import allow_file

    path = allow_file()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    if a.line:
        line = a.line.strip()
        if not line.strip("* ") or "\n" in line:
            raise ValueError("that would allow everything. Give one command")
        if a.remove and line not in lines:
            raise ValueError("that line is not in the list. See it with: ghost-text allow")
        lines = [x for x in lines if x != line] + ([] if a.remove else [line])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(x + "\n" for x in lines), encoding="utf-8")
    print(
        "\n".join(["Runs without a question:", *(f"  {x}" for x in lines)])
        if lines
        else 'Nothing is allowed yet. Example: ghost-text allow "git push --force origin my-*"'
    )
    return 0


def _undo(a) -> int:
    from ghost_text.undo import copies, put_back

    plain = lambda s: "".join(c if c.isprintable() else "?" for c in str(s))  # noqa: E731
    stores = [Path(a.store)] if a.store else [PLUGIN.parent / "undo", OTHERS.parent / "undo"]
    every = sorted(((c, s) for s in stores for c in copies(s)), key=lambda x: x[0]["time"], reverse=True)
    if not a.copy:
        for c, _ in every:
            print(
                f"{c['id']}   {len(c['files']):>5,} files {c['bytes'] / 1e6:>8,.1f} MB   {plain(c.get('project', ''))}   {plain(c.get('command', ''))[:90]}"
            )
        print(
            "Bring one back: ghost-text undo NAME, or ghost-text undo last"
            if every
            else "Nothing was deleted yet, so there is nothing to bring back"
        )
        return 0
    out = put_back(a.copy, next((s for c, s in every if a.copy in ("last", c["id"])), stores[0]))
    print(
        f"{len(out['restored']):,} of {len(out['files']):,} files put back"
        + (". The others were still there and the same" if len(out["restored"]) < len(out["files"]) else "")
    )
    for f in out["restored"][:20]:
        print("  " + plain(f))
    return 0


def _report(a) -> int:
    from ghost_text.guard import report

    out = report(a.log)
    if a.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    first, last = out["days"]
    print(f"{first} to {last}" if first else "The log is empty")
    print(
        f"Texts read from strangers      {out['texts_read']:>8,}\n  with orders to the AI in them {out['texts_with_orders']:>7,}   ({out['pieces_removed']:,} pieces)"
    )
    if out["pictures_not_read"]:
        print(f"  pictures not checked         {out['pictures_not_read']:>8,}")
    answers = (
        f"   ({out['approved']:,} approved, {out['refused']:,} refused)" if out["approved"] + out["refused"] else ""
    )
    print(
        f"Risky or guarded actions       {out['actions']:>8,}\n  needed a person's yes         {out['asked']:>7,}   {answers}\n  blocked                       {out['blocked']:>7,}"
    )
    print(f"Slowest check                  {out['slowest_ms']:>8,} ms")
    for source, n in out["from"].items():
        print(f"  {n:>5}  {''.join(c if c.isprintable() else '?' for c in source)}")
    return 0


HELP = """Stops AI coding agents before they destroy something, and brings deleted files back.

  ghost-text install              protect every coding agent on this computer
  ghost-text try "COMMAND"        what would happen with it? Nothing is run
  ghost-text show                 a page with what your agent does, as it happens
  ghost-text undo                 bring deleted files back
  ghost-text allow "COMMAND"      never ask about it again
  ghost-text status               who is protected, and does it work?
  ghost-text uninstall            take it out again

For agents you build yourself
  demo                            see it in ten seconds
  serve                           the same over HTTP, for any language
  wrap -- COMMAND                 clean what an MCP server sends
  report LOG                      add up the log of a Guard

Check something for hidden orders to an AI
  check FILE, page URL, image FILE, repo FOLDER, verify ANSWER SOURCE

More: agent, mcp, setup. Each has its own help: ghost-text undo --help
Exit code: 0 fine, 1 something found, 2 error"""


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252 and choke on emoji
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in ([], ["-h"], ["--help"], ["help"]):
        print(HELP)
        return 0
    if argv[:1] == ["wrap"]:  # what follows -- belongs to another program
        envfile.load()
        return _wrap(argv[1:])
    p = argparse.ArgumentParser(
        prog="ghost-text", description=__doc__, epilog="exit code: 0 clean, 1 something found, 2 error"
    )
    p.add_argument("--version", action="version", version=f"ghost-text {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    page = sub.add_parser("page", help="read a web page (URL or HTML file) safely")
    page.add_argument("target")
    page.add_argument("--screenshot", action="store_true", help="with --json: include a screenshot")
    page.set_defaults(run=_page)
    check = sub.add_parser("check", help="check a text file, or - for stdin")
    check.add_argument("file")
    check.add_argument("--source", help="where the text came from")
    check.set_defaults(run=_check)
    img = sub.add_parser("image", help="check a picture for orders written or hidden in it")
    img.add_argument("file")
    img.set_defaults(run=_image)
    ver = sub.add_parser("verify", help="check an answer against its sources (files or URLs)")
    ver.add_argument("answer")
    ver.add_argument("sources", nargs="+")
    ver.set_defaults(run=_verify)
    repo = sub.add_parser("repo", help="find instructions hidden in a repository's files")
    repo.add_argument("path", nargs="?", default=".")
    repo.add_argument("--exclude", action="append", default=[], metavar="GLOB")
    for s in (page, check, img, ver, repo):
        s.add_argument("--json", action="store_true")
    sub.add_parser("demo", help="see what it does in ten seconds. Start here")
    agent = sub.add_parser(
        "agent", help="a small agent on this computer: searches, reads pages and the files of one folder. Needs Ollama"
    )
    agent.add_argument("job")
    agent.add_argument("--folder", default=".", help="the only folder it can see")
    agent.add_argument("--model", default="qwen2.5:1.5b")
    agent.add_argument(
        "--url", default="http://localhost:11434/v1", help="any OpenAI-compatible address. Its key goes into MODEL_KEY"
    )
    agent.add_argument("--log", default="ghost.jsonl")
    shw = sub.add_parser("show", help="open a page with what your agent is doing, as it happens")
    shw.add_argument("log", nargs="?", help="the log of a Guard. Without it: the timeline of the Claude Code plugin")
    shw.add_argument("--port", type=int, default=8765)
    shw.add_argument("--no-open", action="store_true", help="don't open the browser")
    und = sub.add_parser("undo", help="bring back files that a command deleted")
    und.add_argument("copy", nargs="?", help="the name of a copy, or last. Without it: a list")
    und.add_argument("--store", help=argparse.SUPPRESS)
    for name, words in (
        ("install", "protect every coding agent on this computer. Start here"),
        ("uninstall", "take it out again"),
    ):
        ins = sub.add_parser(name, help=words)
        ins.add_argument(
            "agents",
            nargs="*",
            metavar="AGENT",
            help="claude, codex, gemini, copilot, antigravity or cursor. Without it: all that are here",
        )
        ins.add_argument(
            "--project", action="store_true", help="only for the project in this folder (codex, gemini and cursor)"
        )
    sub.add_parser("status", help="which agents are protected, and does it work?")
    trying = sub.add_parser("try", help="what would happen with this command? Nothing is run")
    trying.add_argument("line", metavar="COMMAND", help='in quotes: ghost-text try "bash cleanup.sh"')
    alw = sub.add_parser("allow", help="never ask about this command again")
    alw.add_argument(
        "line", metavar="COMMAND", nargs="?", help="in quotes. A * stands for part of it. Without it: the list"
    )
    alw.add_argument("--remove", action="store_true")
    rep = sub.add_parser("report", help="add up the log of a Guard")
    rep.add_argument("log")
    rep.add_argument("--json", action="store_true")
    srv = sub.add_parser("serve", help="run as an HTTP service for agents in any language")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8484)
    sub.add_parser("wrap", help="put in front of an MCP server's command: wrap -- COMMAND ...")
    sub.add_parser("mcp", help="run as an MCP server")
    sub.add_parser("setup", help="once: download the browser, and the small model for mail and tool results (80 MB)")
    a = p.parse_args(argv)
    envfile.load()
    try:
        if a.command == "demo":
            from ghost_text.demo import main as demo

            return demo()
        if a.command == "agent":
            return _agent(a)
        if a.command == "show":
            from ghost_text.show import serve

            serve([Path(a.log)] if a.log else [PLUGIN, OTHERS], a.port, not a.no_open)
            return 0
        if a.command in ("install", "uninstall", "status"):
            return _agents(a)
        if a.command == "try":
            return _try(a)
        if a.command == "allow":
            return _allow(a)
        if a.command == "undo":
            return _undo(a)
        if a.command == "report":
            return _report(a)
        if a.command == "serve":
            try:
                from ghost_text.server import main as service
            except ModuleNotFoundError as e:
                print(
                    f'error: {e.name} is missing. Install the service extra first: pip install "ghost-text[server] @ git+https://github.com/ronaksarda/ghost-text"',
                    file=sys.stderr,
                )
                return 2
            service(a.host, a.port)
            return 0
        if a.command == "mcp":
            try:
                from ghost_text.mcp_server import main as serve
            except ModuleNotFoundError:
                print(
                    'error: install the MCP extra first: pip install "ghost-text[mcp] @ git+https://github.com/ronaksarda/ghost-text"',
                    file=sys.stderr,
                )
                return 2
            serve()
            return 0
        if a.command == "setup":
            from ghost_text.judge import local
            import playwright  # noqa: F401  tells which extra is missing, before anything is downloaded

            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
            local.download()
            print(
                "ready"
                if local.ready()
                else 'Downloaded. To use the small model, also run: pip install "ghost-text[local] @ git+https://github.com/ronaksarda/ghost-text"'
            )
            return 0
        if a.command == "repo":
            return _repo(a)
        out = a.run(a)
    except KeyboardInterrupt:
        return 130
    except ModuleNotFoundError as e:
        extra = {"playwright": "page", "mcp": "mcp", "fastapi": "server", "uvicorn": "server"}.get(
            str(e.name).partition(".")[0]
        )
        print(
            f"error: {e.name} is missing."
            + (
                f' Install it with: pip install "ghost-text[{extra}] @ git+https://github.com/ronaksarda/ghost-text"'
                if extra
                else ""
            ),
            file=sys.stderr,
        )
        return 2
    except Exception as e:  # ScanError, a missing file, no browser installed: one clear line, not a traceback
        missing = "Executable doesn't exist" in str(e)
        print("error: " + ("no browser yet. Run: ghost-text setup" if missing else str(e)), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False)) if a.json else show(out)
    return 1 if out["verdict"] in HOSTILE else 0


if __name__ == "__main__":
    sys.exit(main())
