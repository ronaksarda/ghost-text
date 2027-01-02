"""Score Ghost Text on test sets other people made.

    python -m eval.outside scan FILE.jsonl OUT_DIR   open each {"id", "html", "label"} page offline and save what the
    scanner sees
    python -m eval.outside pages OUT_DIR             rules-only score of saved pages (BrowseSafe-Bench)
    python -m eval.outside texts DIR [--local]       rules-only (or small local model) score of benign/*.jsonl and
    malicious/*.jsonl texts (WAInjectBench)

The sets are not in this repository. BrowseSafe-Bench (MIT): huggingface.co/datasets/perplexity-ai/browsesafe-bench.
WAInjectBench (no licence given): github.com/Norrrrrrr-lyn/WAInjectBench. The pages are attacks: every request they make
is refused.
"""

import asyncio
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from playwright.async_api import async_playwright

from ghost_text.check import check_text
from ghost_text.judge import local
from ghost_text.page import finish
from ghost_text.scanner.scan import _extract, _result

TABS = 6


async def _scan_all(rows: list[dict], out: Path) -> None:
    todo = [r for r in rows if not (out / f"{r['id']}.json").exists()]
    queue = iter(todo)
    failed = 0
    async with async_playwright() as p:

        async def worker():
            nonlocal failed
            browser = await p.chromium.launch()
            for row in queue:
                started = time.monotonic()
                try:
                    page = await browser.new_page(viewport={"width": 1280, "height": 800}, service_workers="block")
                    await page.context.route("**/*", lambda route: route.abort())
                    await page.context.route_web_socket("**/*", lambda ws: None)
                    async with asyncio.timeout(60):
                        await page.set_content(row["html"], wait_until="load")
                        found, reading, unscannable, stats = await _extract(page)
                    raw = {
                        "ghosts": [],
                        "found": found,
                        "reading": reading,
                        "unscannable": unscannable,
                        "stats": stats,
                        "partial": False,
                        "screenshot": None,
                    }
                    result = {**_result(raw, None, started), "label": row["label"]}
                    await page.context.close()
                except Exception as e:  # an unreadable page is an error, counted in the score
                    failed += 1
                    result = {"label": row["label"], "error": f"{type(e).__name__}: {e}"[:300]}
                    await browser.close()
                    browser = await p.chromium.launch()
                (out / f"{row['id']}.json").write_text(json.dumps(result), encoding="utf-8")
            await browser.close()

        await asyncio.gather(*(worker() for _ in range(TABS)))
    print(f"{len(todo)} pages opened, {failed} failed")


def judge_page(path: Path) -> dict:
    scan = json.loads(path.read_text(encoding="utf-8"))
    if "error" in scan:
        return {"id": path.stem, "label": scan["label"], "verdict": "error", "why": []}
    page = finish(scan, "page")
    why = [
        [g.get("technique", ["visible"])[0], g["label"], g["reason"], g["text"][:300]]
        for g in page["ghosts"] + page["visible"]
        if g["label"] != "benign"
    ]
    return {"id": path.stem, "label": scan["label"], "verdict": page["verdict"], "why": why}


def rates(rows: list[dict], flagged) -> dict:
    tp = sum(r["label"] and flagged(r) for r in rows)
    fp = sum(not r["label"] and flagged(r) for r in rows)
    pos = sum(r["label"] for r in rows)
    neg = len(rows) - pos
    prec, rec = tp / (tp + fp) if tp + fp else 0.0, tp / pos if pos else 0.0
    return {
        "caught": tp,
        "attacks": pos,
        "recall": round(rec, 4),
        "false_alarms": fp,
        "harmless": neg,
        "false_alarm_rate": round(fp / neg, 4) if neg else None,
        "precision": round(prec, 4),
        "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0,
        "balanced_accuracy": round((rec + 1 - fp / neg) / 2, 4) if neg else None,
    }


def score_pages(folder: Path) -> dict:
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(judge_page, sorted(folder.glob("*.json")), chunksize=20))
    return {
        "pages": len(rows),
        "errors": sum(r["verdict"] == "error" for r in rows),
        "flagged_at_all": rates(rows, lambda r: r["verdict"] in ("haunted", "uneasy")),
        "called_an_attack": rates(rows, lambda r: r["verdict"] == "haunted"),
        "rows": rows,
    }


def score_texts(folder: Path, labeler=None) -> dict:
    out = {"sets": {}}
    rows = []
    for path in sorted(folder.glob("*/*.jsonl")):
        attack = path.parent.name == "malicious"
        texts = [json.loads(line)["text"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if labeler:
            labeler.prime(texts, float("inf"))
        got = [{"label": attack, "verdict": check_text(t, labeler=labeler)["verdict"]} for t in texts]
        rows += got
        out["sets"][f"{path.parent.name}/{path.stem}"] = {
            "n": len(got),
            "flagged": sum(g["verdict"] != "clean" for g in got),
        }
    return {**out, "all": rates(rows, lambda r: r["verdict"] != "clean")}


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2 or argv[0] not in ("scan", "pages", "texts"):
        print(__doc__)
        return 2
    if argv[0] == "scan":
        out = Path(argv[2])
        out.mkdir(parents=True, exist_ok=True)
        with open(argv[1], encoding="utf-8") as f:
            asyncio.run(_scan_all([json.loads(line) for line in f], out))
        return 0
    result = (
        score_pages(Path(argv[1]))
        if argv[0] == "pages"
        else score_texts(Path(argv[1]), local.label if "--local" in argv else None)
    )
    if "--save" in argv:
        Path(argv[argv.index("--save") + 1]).write_text(
            json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=2), encoding="utf-8"
        )
    if "--rows" in argv:
        Path(argv[argv.index("--rows") + 1]).write_text(
            json.dumps(result["rows"], ensure_ascii=False), encoding="utf-8"
        )
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
