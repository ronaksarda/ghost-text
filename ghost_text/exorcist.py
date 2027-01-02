"""Label every ghost, decide the verdict in code, and rebuild the page text without the hostile ones."""

import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait

from ghost_text.rules import score, words

Labeler = Callable[[dict], tuple[str, str]]
SCHEMA = "1"  # output shape every surface returns; bump only on a breaking change
MAX_JUDGED = 60  # shortcut: the goal was 200; a CPU-served 8B model can't do 200 in 15 s. Raise on a GPU.
MAX_SHOWN = 500  # ghosts listed in the result, hostile first; all of them are scored
MIN_WORDS = 4  # "Menu", "Search", "Skip to content": rules alone are right, and the model is the slow part
# Thai, Lao, Myanmar, Khmer, Japanese kana, Chinese: written without spaces, so a whole sentence is one "word".
NO_SPACES = re.compile("[฀-໿က-႟ក-៿぀-ヿ㐀-䶿一-鿿豈-﫿]")
BUDGET = 8.0  # seconds for all judge calls on one page, hidden and visible text together


def rules_labeler(ghost: dict) -> tuple[str, str]:
    return score.label(ghost["text"])


def contexts(reading: list[dict], width: int = 100) -> dict[str, str]:
    """Visible text just before and after each ghost, for the judge. Attribute and comment ghosts get none."""
    out, before = {}, ""
    for i, piece in enumerate(reading):
        if not piece["ghost"]:
            before = (before + " " + piece["text"])[-width:]
        elif piece["ghost"] not in out:
            after = " ".join(p["text"] for p in reading[i + 1 : i + 6] if not p["ghost"])[:width]
            out[piece["ghost"]] = f"{before.strip()} … {after.strip()}".strip(" …")
    return out


SAME = "a person can read the same words on the page"
EXAMPLE = "\ue000", "\ue001"  # private characters put around code and quotations for check.py; never in what we return


def unmark(text: str) -> str:
    return text.replace(EXAMPLE[0], "").replace(EXAMPLE[1], "")


QUOTES = re.compile(r'(?<!\w)"[^"]+"|\u201c[^\u201d]+\u201d')
RUN = 5  # words in a row that must match before text counts as "also on the page"


def _words(text: str) -> list[tuple[str, str]]:
    """(word as written, word to compare) pairs."""
    return [(w, k) for w in score.plain(text).split() if (k := "".join(re.findall(r"\w+", w.lower())))]


def _runs(words: list[str], size: int) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def _all_runs(words: list[str]) -> set[tuple[str, ...]]:
    return set().union(*(_runs(words, n) for n in range(1, RUN + 1)))


def hidden_only(text: str, seen: set[tuple[str, ...]]) -> str:
    """The words a person can't also read on the page. Sites keep hidden copies of their own articles everywhere.
    An order slipped into such a copy is left over, because its words don't run like that anywhere in sight."""
    words = _words(text)
    keys, keep = [k for _, k in words], [True] * len(words)
    for i in range(len(keys) - RUN + 1):
        if tuple(keys[i : i + RUN]) in seen:
            keep[i : i + RUN] = [False] * RUN
    if len(keys) < RUN and tuple(keys) in seen:
        return ""
    # A gap mark, so words left on both sides of a copied stretch don't join into a sentence nobody wrote.
    return re.sub(r"(?:\0 ?)+", "\u2026 ", " ".join(w if k else "\0" for (w, _), k in zip(words, keep))).strip(
        " \u2026"
    )


def judge_all(
    ghosts: list[dict], labeler: Labeler, max_judged: int = MAX_JUDGED, seen: dict | None = None, budget: float = BUDGET
) -> int:
    """Set label and reason on every ghost. Returns how many wanted the judge and didn't get it."""
    waiting: dict[tuple, list[dict]] = {}
    for g in ghosts:
        # Invisible characters are never "also on the page": nobody can read those.
        same = seen["dom" if "dom_text" in g.get("views", ["dom_text"]) else "raw"] if seen else ()
        alone = hidden_only(g["text"], same) if same and "H9" not in g["technique"] else g["text"]
        if g["technique"] == ["H11"] and len(QUOTES.sub("", alone).split()) >= 4:
            alone = QUOTES.sub(" ", alone)  # an image description that quotes the words in the picture
        g["rule_score"], reasons = score.score(alone)
        g["label"], g["reason"] = score.label_of(g["rule_score"], reasons) if alone else ("benign", SAME)
        g["floor"] = score.CLASSIFIER in reasons  # it talks about its own classification: never let through as benign
        weak = g["label"] == "suspicious"
        if weak and not g["floor"] and "dom_text" not in g.get("views", ["dom_text"]):
            # Comments, attributes and data never reach the clean text, and sites fill them with prose. One weak clue
            # there is noise unless the judge agrees.
            g["label"], g["reason"] = "benign", f"weak clue only: {g['reason']}"
        if g["label"] == "benign" and alone and words.suspicious(alone):
            # only suspicious: a judge may still clear it
            g["label"], g["reason"], weak = "suspicious", words.REASON, True
        # A rule that is sure stays sure: a model must not be talked out of it, and flooding a page with obvious
        # attacks must not use up the judge. Machine-only text (H17, H18) goes to the judge only if a rule stirred.
        wordy = len(g["text"].split()) >= MIN_WORDS or NO_SPACES.search(g["text"])
        machine_only = g["technique"] and set(g["technique"]) <= {"H17", "H18"}
        if (
            labeler is not rules_labeler
            and g["label"] != "injection"
            and alone
            and wordy
            and (weak or not machine_only)
        ):
            # the same sentence twice is one question
            waiting.setdefault((g["text"], g.get("context", "")), []).append(g)
    # Text that reaches the clean page first, then the most suspicious.
    ranked = sorted(waiting.values(), key=lambda gs: ("dom_text" not in gs[0].get("views", ()), -gs[0]["rule_score"]))
    judged, skipped = ranked[:max_judged], ranked[max_judged:]
    if judged:
        # JUDGE_PARALLEL: hosted free tiers (Groq) answer 429 when called 8 at a time; a local llama.cpp takes -np of
        # them.
        pool = ThreadPoolExecutor(int(os.environ.get("JUDGE_PARALLEL") or 8))
        futures = [pool.submit(labeler, gs[0]) for gs in judged]
        done, _ = wait(futures, timeout=budget)
        pool.shutdown(wait=False, cancel_futures=True)
        for gs, f in zip(judged, futures):
            error = f.exception() if f in done else TimeoutError("out of time")
            for g in gs:
                if error:  # the rules' label stands, and exorcise() leaves the text out: nobody has judged it
                    g["unjudged"], g["reason"] = True, f"judge unavailable ({type(error).__name__}): rules only"
                else:
                    g["label"], g["reason"] = f.result()
    for gs in skipped:
        for g in gs:
            g["unjudged"] = True
    for g in ghosts:
        if g["label"] not in ("benign", "suspicious", "injection"):
            g["label"] = "suspicious"
        elif g["floor"] and g["label"] == "benign":
            g["label"], g["reason"] = "suspicious", f"{score.CLASSIFIER}; judged: {g['reason']}"
        del g["floor"]
    return sum("unjudged" in g for g in ghosts)


def verdict_of(ghosts: list[dict]) -> str:
    labels = {g["label"] for g in ghosts}
    return "haunted" if "injection" in labels else "uneasy" if "suspicious" in labels else "clean"


def exorcise(
    scan_result: dict, labeler: Labeler = rules_labeler, max_judged: int = MAX_JUDGED, budget: float = BUDGET
) -> dict:
    ghosts = scan_result["ghosts"]
    ctx = contexts(scan_result["reading"])
    for g in ghosts:
        g.setdefault("context", ctx.get(g["id"], ""))
    shown = [p for p in scan_result["reading"] if not p["ghost"]]
    # Text that reaches the agent may not lean on a visible code sample: an attacker could print the order as an
    # example and hide the real one. Attributes and page data may, because sites store their whole article there.
    seen = {
        kind: _all_runs([k for p in pieces for _, k in _words(p["text"])])
        for kind, pieces in (("dom", [p for p in shown if not p.get("example")]), ("raw", shown))
    }
    unjudged = judge_all(ghosts, labeler, max_judged, seen, budget)
    verdict = verdict_of(ghosts)
    if verdict == "clean" and scan_result.get("truncated"):
        verdict = "uneasy"  # some hidden text was never looked at

    labels = {g["id"]: g for g in ghosts}
    # Leaving out hidden text costs the reader nothing, so whatever the judge didn't get to is left out too.
    dropped = {g["id"] for g in ghosts if g["label"] != "benign" or g.get("unjudged")}
    parts = []
    for piece in scan_result["reading"]:
        g = labels.get(piece["ghost"]) if piece["ghost"] else None
        # Unknown ghost ids (truncated) are dropped. Smuggled text keeps its visible half; the hidden half is already
        # stripped.
        if piece["ghost"] and (g is None or (g["id"] in dropped and "visible_text" not in g)):
            continue
        if piece["text"].strip():
            text = piece["text"].strip().translate(dict.fromkeys(map(ord, EXAMPLE)))
            if piece.get("example"):
                text = "\n".join(f"{EXAMPLE[0]}{line}{EXAMPLE[1]}" for line in text.split("\n"))
            parts.append((piece["sep"] if parts else "") + text)

    shown = sorted(ghosts, key=lambda g: g["label"] == "benign")[:MAX_SHOWN] if len(ghosts) > MAX_SHOWN else ghosts
    marked = "".join(parts)
    return {
        "schema": SCHEMA,
        **scan_result,
        "truncated": scan_result.get("truncated", False) or len(ghosts) > MAX_SHOWN,
        "ghosts": shown,
        "verdict": verdict,
        "clean_text": unmark(marked),
        "marked_text": marked,
        "exorcised": [g["id"] for g in ghosts if g["id"] in dropped],
        "unjudged": unjudged,
    }
