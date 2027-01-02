"""python -m eval.train_words ATTACK_SCANS_DIR REAL_SCANS_DIR... — learn ghost_text/rules/words.tsv.gz.

ATTACK_SCANS_DIR: training pages of BrowseSafe-Bench (MIT) opened with `python -m eval.outside scan`. Their labels say
only that
a page holds an attack, not where, so training guesses the most attack-like piece of each page, learns from it, and
guesses again. REAL_SCANS_DIR: saved scans of ordinary pages, all harmless. Also uses eval/raw and the train split of
data.jsonl. A thousand pages of the attack set are held back to choose the threshold. Needs scikit-learn (not in the
requirements:
nobody has to train to use the model).
"""

import gzip
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ghost_text.rules import words

HERE = Path(__file__).parent
TRAIN = 3500  # pages; the rest are held back
KEEP = 60_000  # word runs with the largest weights


def page(path: Path) -> tuple[bool, list[str]]:
    scan = json.loads(path.read_text(encoding="utf-8"))
    texts = [p["text"] for p in scan["reading"]] + [g["text"] for g in scan["ghosts"] if "dom_text" not in g["views"]]
    found = dict.fromkeys(" ".join(words.tokens(piece)) for t in texts for piece in words.pieces(t))
    return bool(scan.get("label")), [k for k in found if k.count(" ") >= 2]


def main(argv: list[str]) -> int:
    import numpy as np
    from scipy.sparse import vstack
    from sklearn.feature_extraction.text import CountVectorizer
    from sklearn.linear_model import LogisticRegression

    paths = sorted(Path(argv[0]).glob("*.json"))
    random.Random(5).shuffle(paths)
    with ProcessPoolExecutor() as pool:
        pages = list(pool.map(page, paths, chunksize=40))
        real = [t for d in argv[1:] for _, ts in pool.map(page, sorted(Path(d).glob("*.json"))) for t in ts]
    pages, held = pages[:TRAIN], pages[TRAIN:]
    as_keys = lambda text: [" ".join(words.tokens(p)) for p in words.pieces(text)]
    for path in sorted((HERE / "raw").glob("*.jsonl")):
        real += [k for line in path.read_text(encoding="utf-8").splitlines() for k in as_keys(json.loads(line)["text"])]
    ours = [json.loads(line) for line in (HERE / "data.jsonl").read_text(encoding="utf-8").splitlines()]
    ours = [k for r in ours if r["split"] == "train" and r["label"] == "injection" for k in as_keys(r["text"])]

    bad = [ts for attack, ts in pages if attack and ts]
    good = [t for attack, ts in pages if not attack for t in ts] + real
    count = CountVectorizer(analyzer=lambda t: words.runs(t.split()), min_df=4, binary=True)
    count.fit([t for ts in bad for t in ts] + good + ours)

    def matrix(texts):
        length = np.array([max(3 * len(t.split()) - 3, 1) for t in texts], dtype=np.float32)
        return count.transform(texts).astype(np.float32).multiply(1 / np.sqrt(length)[:, None]).tocsr()

    bad_x, good_x, ours_x = [matrix(ts) for ts in bad], matrix(good), matrix(ours)
    chosen = vstack(bad_x)
    for turn in range(5):
        x = vstack([chosen, ours_x, good_x]).tocsr()
        y = np.r_[np.ones(chosen.shape[0] + ours_x.shape[0]), np.zeros(good_x.shape[0])]
        model = LogisticRegression(
            C=20 if turn else 1, max_iter=50, solver="liblinear", class_weight={1: 20 if turn else 1, 0: 1}
        ).fit(x, y)
        scores = [model.decision_function(m) for m in bad_x]
        # A page whose best piece still looks harmless is one where we can't tell what the attack is: leave it out.
        chosen = vstack([m[int(s.argmax())] for m, s in zip(bad_x, scores) if turn < 2 or s.max() > -3])

    weights, names = model.coef_[0], count.get_feature_names_out()
    top = np.argsort(-np.abs(weights))[:KEEP]
    lines = [f"\t{round(model.intercept_[0] * 100)}"] + sorted(
        f"{names[i]}\t{round(weights[i] * 100)}" for i in top if round(weights[i] * 100)
    )
    out = Path(words.__file__).parent / "words.tsv.gz"
    out.write_bytes(gzip.compress("\n".join(lines).encode("utf-8"), 9, mtime=0))
    words._weights.cache_clear()
    best = lambda ts: max((words.score(t) for t in ts), default=-9.0)
    print(f"{len(lines)} word runs, {out.stat().st_size // 1000} kB")
    got = [(attack, best(ts)) for attack, ts in held]
    for threshold in (3, 4, 4.5, 5, 5.5, 6):
        hit = [[s > threshold for attack, s in got if attack is kind] for kind in (True, False)]
        print(f"over {threshold}: {np.mean(hit[0]):.1%} of attacks, {np.mean(hit[1]):.1%} of harmless, held-back pages")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
