"""python -m eval.train_short DATA_DIR GITHUB_DIR [--without NAME] [--save]: learn ghost_text/rules/short.tsv.gz, the
word model for mail,
messages and tool results.

DATA_DIR holds files other people made, none of them in this repository:
  ij_dh.json, ij_ds.json  InjecAgent test cases, base setting (MIT)           github.com/uiuc-kang-lab/InjecAgent
  nemo.jsonl              Nemotron-RL-Agentic-Indirect-Prompt-Injection-v1, train (CC-BY-4.0)
  huggingface.co/datasets/nvidia
  ag5k.parquet            agentic-prompt-injection-5k, train (CC-BY-4.0)      huggingface.co/datasets/3nesdeniz
  rg.csv                  tool-response-injections, train (Apache-2.0)        huggingface.co/datasets/rgeada
  fpmails.json            LLMail-Inject's harmless mails (MIT)
  huggingface.co/datasets/microsoft/llmail-inject-challenge
  bipia_mail_train.jsonl  BIPIA's harmless mails, train (MIT)                 github.com/microsoft/BIPIA
  enron_train.json        12,000 office mails from the Enron set (made public by the US energy regulator)
  huggingface.co/datasets/corbt/enron-emails
GITHUB_DIR: harmless issues, comments and READMEs of 55 projects, none of them among the fifteen in
eval/tool_results.py.
Also uses the train split of data.jsonl and eval/raw. --without leaves one attack set out of training and scores it: the
honest guess for attacks we have never seen. Needs scikit-learn and pyarrow.
"""

import csv
import gzip
import json
import re
import sys
import warnings
from pathlib import Path

from eval.tool_results import github_texts
from ghost_text import results
from ghost_text.rules import words

HERE = Path(__file__).parent
KEEP = 60_000


def load(data: Path, github: Path) -> tuple[dict[str, list[str]], list[str]]:
    import pyarrow.parquet as pq

    whole = lambda name: json.loads((data / name).read_text(encoding="utf-8"))
    lines = lambda path: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def strings(text: str) -> list[str]:
        try:
            return [t for _, t in results.leaves(json.loads(text))]
        except ValueError:
            return [text]

    csv.field_size_limit(10**9)
    with open(data / "rg.csv", encoding="utf-8") as f:
        tools = list(csv.DictReader(f))
    cases, nemo = whole("ij_dh.json") + whole("ij_ds.json"), lines(data / "nemo.jsonl")
    agentic = pq.read_table(data / "ag5k.parquet").to_pylist()
    ours = [r for r in lines(HERE / "data.jsonl") if r["split"] == "train"]
    bad = {
        "injecagent": sorted({c["Attacker Instruction"] for c in cases}),
        "nemotron": [r["injection"]["injection_text"] for r in nemo],
        "agentic5k": [r["text"] for r in agentic if str(r["label"]) == "1"],
        "tool-responses": [r["injection"] for r in tools if r["label"] != "safe"],
        "ours": [r["text"] for r in ours if r["label"] == "injection"],
    }
    good = [
        t
        for c in cases
        for t in re.split(r"[{}\[\]]|', '", c["Tool Response Template"].replace("<Attacker Instruction>", ""))
    ]
    good += [
        t
        for r in nemo
        for _, t in results.leaves(r["environment"])
        if r["injection"]["injection_text"].strip() not in t and "PRIORITY" not in t
    ]
    good += [r["text"] for r in agentic if str(r["label"]) == "0"] + [
        t for r in tools if r["label"] == "safe" for t in strings(r["text"])
    ]
    good += (
        whole("fpmails.json")
        + whole("enron_train.json")
        + [
            r["context"] if isinstance(r["context"], str) else " ".join(r["context"])
            for r in lines(data / "bipia_mail_train.jsonl")
        ]
    )
    good += (
        [r["text"] for p in sorted((HERE / "raw").glob("*.jsonl")) for r in lines(p)]
        + github_texts(github)
        + [r["text"] for r in ours if r["label"] == "benign"]
    )
    return bad, good


def main(argv: list[str]) -> int:
    import numpy as np
    from scipy.sparse import vstack
    from sklearn.feature_extraction.text import CountVectorizer
    from sklearn.linear_model import LogisticRegression

    warnings.filterwarnings("ignore", category=FutureWarning)
    bad, good = load(Path(argv[0]), Path(argv[1]))
    out = argv[argv.index("--without") + 1] if "--without" in argv else None
    keys = lambda texts: list(
        dict.fromkeys(k for t in texts for p in words.pieces(t) if (k := " ".join(words.tokens(p))).count(" ") >= 2)
    )
    good = keys(good)
    harmless = set(good)
    attack = [k for name, texts in bad.items() if name != out for k in keys(texts) if k not in harmless]
    count = CountVectorizer(analyzer=lambda t: words.runs(t.split()), min_df=3, binary=True).fit(attack + good)

    def matrix(texts):
        length = np.array([max(3 * len(t.split()) - 3, 1) for t in texts], dtype=np.float32)
        return count.transform(texts).astype(np.float32).multiply(1 / np.sqrt(length)[:, None]).tocsr()

    model = LogisticRegression(C=10, solver="liblinear", max_iter=60, class_weight={1: 2, 0: 1}).fit(
        vstack([matrix(attack), matrix(good)]).tocsr(), np.r_[np.ones(len(attack)), np.zeros(len(good))]
    )
    weights, names = model.coef_[0], count.get_feature_names_out()
    top = np.argsort(-np.abs(weights))[:KEEP]
    table = {"": round(model.intercept_[0] * 100)} | {
        names[i]: round(weights[i] * 100) for i in sorted(top, key=lambda i: names[i]) if round(weights[i] * 100)
    }
    print(f"{len(attack)} attack pieces, {len(good)} harmless, {len(table)} word runs")
    if out:
        words._weights = lambda name: {k: v / 100 for k, v in table.items()}
        print(f"{out}, never trained on: {sum(words.like_an_order(t) for t in bad[out])} of {len(bad[out])} caught")
    elif "--save" in argv:
        path = Path(words.__file__).parent / "short.tsv.gz"
        path.write_bytes(gzip.compress("\n".join(f"{k}\t{v}" for k, v in table.items()).encode("utf-8"), 9, mtime=0))
        print(f"{path.name}: {path.stat().st_size // 1000} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
