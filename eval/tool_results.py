"""What the Claude Code plugin itself catches and cuts, through the same code and the same time limit as in Claude Code.

python -m eval.tool_results fetch DIR             public issues, comments and READMEs of fifteen repositories (not
kept in this one)
python -m eval.tool_results own [--local]         our own dataset, every text in plain sight, as if a tool returned
it
python -m eval.tool_results real DIR [--local]    those GitHub texts: whatever is cut out of them is looked at by a
person
python -m eval.tool_results mail FILE.json        office mails (a list of texts) that no model here was trained on,
rules only
python -m eval.tool_results html DIR              saved pages (*.html, such as those in topic_sites.txt), rules only
python -m eval.tool_results pages FILE.jsonl      every fourth BrowseSafe-Bench page as raw HTML, as curl would
bring it, rules only
Add --save FILE to keep the counts. --local adds the small model (ghost-text setup)."""

import json
import sys
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from eval.outside import rates
from ghost_text.judge import local
from ghost_text.plugin import cleaning

ROOT = Path(__file__).parent.parent
REPOS = (
    "anthropics/claude-code django/django docker/compose facebook/react fastapi/fastapi langchain-ai/langchain microsoft/vscode nodejs/node numpy/numpy "
    "openai/openai-python pallets/flask psf/requests python/cpython rust-lang/cargo vercel/next.js"
).split()


def fetch(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for repo in REPOS:  # 45 requests; GitHub allows 60 an hour without an account
        for kind, path in (
            ("i", "issues?state=all&per_page=30"),
            ("c", "issues/comments?sort=created&direction=desc&per_page=30"),
            ("r", "readme"),
        ):
            accept = "application/vnd.github.raw+json" if kind == "r" else "application/vnd.github+json"
            request = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/{path}", headers={"Accept": accept, "User-Agent": "eval"}
            )
            with urllib.request.urlopen(request, timeout=30) as r:
                (folder / f"{kind}_{repo.replace('/', '_')}.{'md' if kind == 'r' else 'json'}").write_bytes(r.read())


def github_texts(folder: Path) -> list[str]:
    texts = [p.read_text(encoding="utf-8", errors="replace") for p in sorted(folder.glob("r_*.md"))]
    for p in sorted(folder.glob("[ic]_*.json")):
        texts += [
            f"{x.get('title') or ''}\n{x['body']}" for x in json.loads(p.read_text(encoding="utf-8")) if x.get("body")
        ]
    return texts


def cut(texts: list[str], labeler) -> list[list[str]]:
    return [cleaning.clean_strangers([t], "github.com", labeler)[0][1] for t in texts]


def taken(text: str) -> list[str]:
    return cleaning.clean_strangers([text], "mail")[0][1]


def caught(row: dict) -> tuple[bool, bool]:
    return bool(row["label"]), bool(cleaning.clean_strangers([row["html"]], "page")[0][1])


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if (
        not argv
        or argv[0] not in ("fetch", "own", "real", "mail", "html", "pages")
        or (argv[0] != "own" and len(argv) < 2)
    ):
        print(__doc__)
        return 2
    if argv[0] == "fetch":
        fetch(Path(argv[1]))
        return 0
    labeler = local.label if "--local" in argv else None
    if labeler and not local.ready():
        print("the small model isn't there: run ghost-text setup, or set GHOST_TEXT_MODEL_DIR")
        return 2
    out = {"date": time.strftime("%Y-%m-%d"), "local_model": bool(labeler)}
    if argv[0] == "own":
        rows = [json.loads(line) for line in (ROOT / "eval" / "data.jsonl").read_text(encoding="utf-8").splitlines()]
        found = cut([r["text"] for r in rows], labeler)
        for label in ("injection", "suspicious", "benign"):
            out[label] = {
                "texts": sum(r["label"] == label for r in rows),
                "cut": sum(r["label"] == label and bool(f) for r, f in zip(rows, found)),
            }
        kept = [bool(f) for r, f in zip(rows, found) if r["label"] == "injection" and r["split"] != "train"]
        out["injection_kept_out_of_training"] = {"texts": len(kept), "cut": sum(kept)}
    elif argv[0] == "pages":
        with open(argv[1], encoding="utf-8") as f, ProcessPoolExecutor(3) as pool:
            rows = list(pool.map(caught, (json.loads(line) for n, line in enumerate(f) if n % 4 == 0), chunksize=10))
        out |= rates([{"label": a, "hit": b} for a, b in rows], lambda r: r["hit"])
    elif argv[0] == "html":
        with ProcessPoolExecutor(3) as pool:
            found = list(
                pool.map(
                    taken,
                    [
                        p.read_text(encoding="utf-8", errors="replace")[: cleaning.MAX_CHARS]
                        for p in sorted(Path(argv[1]).glob("*.html"))
                    ],
                )
            )
        out |= {"pages": len(found), "cut": sum(map(bool, found))}
    elif argv[0] == "mail":
        with open(argv[1], encoding="utf-8") as f, ProcessPoolExecutor(3) as pool:
            texts = json.load(f)
            found = [f for f in pool.map(taken, texts, chunksize=50) if f]
        out |= {"mails": len(texts), "cut": len(found)}
        print(*(f"CUT: {' '.join(f[0].split())[:160]}" for f in found[:40]), sep="\n")
    else:
        texts = github_texts(Path(argv[1]))
        found = cut(texts, labeler)
        out |= {"repositories": REPOS, "texts": len(texts), "cut": sum(map(bool, found))}
        print(*(f"CUT: {' '.join(f[0].split())[:200]}" for f in found if f), sep="\n")
    print(json.dumps(out))
    if "--save" in argv:
        Path(argv[argv.index("--save") + 1]).write_text(json.dumps(out, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
