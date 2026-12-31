"""python -m eval.sites — read every site in eval/sites.txt with rules only: false alarms, and how much smaller the clean text is.

These are ordinary, well-known sites, so anything flagged is taken as a false alarm. Writes eval/results/sites.json.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ghost_text import read_page
from ghost_text.judge import client as judge

HERE = Path(__file__).parent


def one(url: str) -> dict:
    try:
        page = read_page(url)
    except Exception as e:  # a site that refuses us is counted, not worked around
        return {"url": url, "error": str(e)[:200]}
    flagged = [{"reason": g["reason"], "text": g["text"][:200]} for g in page["ghosts"] + page["visible"] if g["label"] != "benign"]
    return {"url": url, "verdict": page["verdict"], "html_chars": page["stats"]["html_chars"], "clean_chars": len(page["clean_text"]), "flagged": flagged}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    judge.configured = lambda: False
    with ThreadPoolExecutor(2) as pool:  # each one is a browser
        rows = list(pool.map(one, (HERE / "sites.txt").read_text().split()))
    read = [r for r in rows if "error" not in r]
    cut = sorted(1 - r["clean_chars"] / r["html_chars"] for r in read)
    out = {"read": len(read), "refused": len(rows) - len(read), "flagged": sum(r["verdict"] != "clean" for r in read),
           "median_cut": round(cut[len(cut) // 2], 4), "smallest_cut": round(cut[0], 4), "sites": rows}
    (HERE / "results" / "sites.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "sites"}))
    for r in read:
        for f in r["flagged"][:3]:
            print(r["url"], "|", f["reason"], "|", f["text"][:120].replace("\n", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
