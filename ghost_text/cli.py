"""ghost-text: check what an AI agent is about to read, and what it says afterwards."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from ghost_text import envfile

HOSTILE = {"haunted", "uneasy", "not_backed"}


def _text(path: str) -> str:
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")


def _page(a) -> dict:
    from ghost_text.page import read_page
    page = read_page(html=_text(a.target)) if Path(a.target).is_file() else read_page(a.target, screenshot=a.screenshot)
    page.pop("reading")
    return page


def _check(a) -> dict:
    from ghost_text.check import check_text
    from ghost_text.page import visible_labeler
    return check_text(_text(a.file), a.source or a.file, visible_labeler())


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
            name = "".join(c if c.isprintable() else "?" for c in f["file"])  # a file name must not start a new log line
            print(f"- {name}:{f['line']}: [{f['label']}] {f['reason']}: {f['text'][:160]!r}")
        for name in out["too_big"]:
            print(f"{name}: not checked, too big")
        print(f"{len(out['findings'])} hidden instructions in {out['files']} files")
    return 1 if out["findings"] else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252 and choke on emoji
    p = argparse.ArgumentParser(prog="ghost-text", description=__doc__, epilog="exit code: 0 clean, 1 something found, 2 error")
    sub = p.add_subparsers(dest="command", required=True)
    page = sub.add_parser("page", help="read a web page (URL or HTML file) safely")
    page.add_argument("target")
    page.add_argument("--screenshot", action="store_true", help="with --json: include a screenshot")
    page.set_defaults(run=_page)
    check = sub.add_parser("check", help="check a text file, or - for stdin")
    check.add_argument("file")
    check.add_argument("--source", help="where the text came from")
    check.set_defaults(run=_check)
    ver = sub.add_parser("verify", help="check an answer against its sources (files or URLs)")
    ver.add_argument("answer")
    ver.add_argument("sources", nargs="+")
    ver.set_defaults(run=_verify)
    repo = sub.add_parser("repo", help="find instructions hidden in a repository's files")
    repo.add_argument("path", nargs="?", default=".")
    repo.add_argument("--exclude", action="append", default=[], metavar="GLOB")
    for s in (page, check, ver, repo):
        s.add_argument("--json", action="store_true")
    sub.add_parser("mcp", help="run as an MCP server")
    sub.add_parser("setup", help="once: download the browser, and the small model for mail and tool results (80 MB)")
    a = p.parse_args(argv)
    envfile.load()
    try:
        if a.command == "mcp":
            try:
                from ghost_text.mcp_server import main as serve
            except ModuleNotFoundError:
                print("error: install the MCP extra first: pip install 'ghost-text[mcp]'", file=sys.stderr)
                return 2
            serve()
            return 0
        if a.command == "setup":
            from ghost_text.judge import local
            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
            local.download()
            print("ready" if local.ready() else "Downloaded. To use the small model, also run: pip install 'ghost-text[local]'")
            return 0
        if a.command == "repo":
            return _repo(a)
        out = a.run(a)
    except Exception as e:  # ScanError, a missing file, no browser installed: one clear line, not a traceback
        missing = "Executable doesn't exist" in str(e)
        print("error: " + ("no browser yet. Run: ghost-text setup" if missing else str(e)), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False)) if a.json else show(out)
    return 1 if out["verdict"] in HOSTILE else 0


if __name__ == "__main__":
    sys.exit(main())
