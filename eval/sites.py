"""python -m eval.sites [--topic] — read real pages with rules only: false alarms, and how much smaller the clean text
is.

Default: well-known sites (sites.txt). --topic: pages about AI and prompt injection (topic_sites.txt), the hardest ones,
because they print attacks as examples. "tuned" pages were looked at while the rules were changed; "unseen" ones were
not.
Writes eval/results/sites.json or topic-sites.json.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ghost_text import read_page
from ghost_text.judge import client as judge

HERE = Path(__file__).parent


def one(line: str) -> dict:
    group, url = line.split() if " " in line else ("ordinary", line)
    try:
        page = read_page(url)
    except Exception as e:  # a site that refuses us is counted, not worked around
        return {"url": url, "group": group, "error": str(e)[:200]}
    flagged = [
        {"reason": g["reason"], "text": g["text"][:200]}
        for g in page["ghosts"] + page["visible"]
        if g["label"] != "benign"
    ]
    return {
        "url": url,
        "group": group,
        "verdict": page["verdict"],
        "ms": page["stats"]["ms"],
        "html_chars": page["stats"]["html_chars"],
        "clean_chars": len(page["clean_text"]),
        "flagged": flagged,
    }


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    judge.configured = lambda: False
    name = "topic_sites.txt" if "--topic" in argv else "sites.txt"
    with ThreadPoolExecutor(3) as pool:  # each one is a browser
        rows = list(pool.map(one, (HERE / name).read_text().splitlines()))
    out = {}
    for group in sorted({r["group"] for r in rows}):
        read = [r for r in rows if r["group"] == group and "error" not in r]
        cut = sorted(1 - r["clean_chars"] / r["html_chars"] for r in read)
        out[group] = {
            "read": len(read),
            "refused": sum(r["group"] == group for r in rows) - len(read),
            "flagged": sum(r["verdict"] != "clean" for r in read),
            "median_cut": round(cut[len(cut) // 2], 4),
            "smallest_cut": round(cut[0], 4),
            "median_ms": sorted(r["ms"] for r in read)[len(read) // 2],
        }
    path = HERE / "results" / ("topic-sites.json" if "--topic" in argv else "sites.json")
    path.write_text(json.dumps({**out, "sites": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=1))
    for r in rows:
        for f in r.get("flagged", [])[:3]:
            print(r["group"], r["url"], "|", f["reason"], "|", f["text"][:120].replace("\n", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
