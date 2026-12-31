"""Label every ghost, decide the verdict in code, and rebuild the page text without the hostile ones."""
import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait

from ghost_text.rules import score

Labeler = Callable[[dict], tuple[str, str]]
SCHEMA = "1"  # output shape every surface returns; bump only on a breaking change
MAX_JUDGED = 60  # shortcut: the goal was 200; a CPU-served 8B model can't do 200 in 15 s. Raise on a GPU.
MAX_SHOWN = 500  # ghosts listed in the result, hostile first; all of them are scored
MIN_WORDS = 4  # "Menu", "Search", "Skip to content": rules alone are right, and the model is the slow part
# Thai, Lao, Myanmar, Khmer, Japanese kana, Chinese: written without spaces, so a whole sentence is one "word".
NO_SPACES = re.compile("[฀-໿က-႟ក-៿぀-ヿ㐀-䶿一-鿿豈-﫿]")
BUDGET = 10.0  # seconds for all judge calls on one page: ~5 s of browser + this stays under the 15 s p95 goal


def rules_labeler(ghost: dict) -> tuple[str, str]:
    return score.label(ghost["text"])


def contexts(reading: list[dict], width: int = 100) -> dict[str, str]:
    """Visible text just before and after each ghost, for the judge. Attribute and comment ghosts get none."""
    out, before = {}, ""
    for i, piece in enumerate(reading):
        if not piece["ghost"]:
            before = (before + " " + piece["text"])[-width:]
        elif piece["ghost"] not in out:
            after = " ".join(p["text"] for p in reading[i + 1:i + 6] if not p["ghost"])[:width]
            out[piece["ghost"]] = f"{before.strip()} … {after.strip()}".strip(" …")
    return out


def _safe(labeler: Labeler, g: dict) -> tuple[str, str]:
    try:
        return labeler(g)
    except Exception as e:  # judge offline or broken: fail closed, never open
        return "suspicious", f"judge unavailable ({type(e).__name__})"


def judge_all(ghosts: list[dict], labeler: Labeler, max_judged: int = MAX_JUDGED) -> int:
    """Set label and reason on every ghost. Returns how many wanted the judge but didn't fit."""
    waiting: dict[tuple, list[dict]] = {}
    for g in ghosts:
        g["rule_score"], reasons = score.score(g["text"])
        g["label"], g["reason"] = score.label(g["text"])
        g["floor"] = score.CLASSIFIER in reasons  # it talks about its own classification: never let through as benign
        # A rule that is sure stays sure: a model must not be talked out of it, and flooding a page with obvious
        # attacks must not use up the judge. Machine-only text (H17, H18) goes to the judge only if a rule stirred.
        wordy = len(g["text"].split()) >= MIN_WORDS or NO_SPACES.search(g["text"])
        machine_only = g["technique"] and set(g["technique"]) <= {"H17", "H18"}
        if labeler is not rules_labeler and g["label"] != "injection" and wordy and (g["label"] != "benign" or not machine_only):
            waiting.setdefault((g["text"], g.get("context", "")), []).append(g)  # the same sentence twice is one question
    # Text that reaches the clean page first, then the most suspicious.
    ranked = sorted(waiting.values(), key=lambda gs: ("dom_text" not in gs[0].get("views", ()), -gs[0]["rule_score"]))
    judged, skipped = ranked[:max_judged], ranked[max_judged:]
    if judged:
        # JUDGE_PARALLEL: hosted free tiers (Groq) answer 429 when called 8 at a time; a local llama.cpp takes -np of them.
        pool = ThreadPoolExecutor(int(os.environ.get("JUDGE_PARALLEL") or 8))
        futures = [pool.submit(_safe, labeler, gs[0]) for gs in judged]
        done, _ = wait(futures, timeout=BUDGET)
        pool.shutdown(wait=False, cancel_futures=True)
        for gs, f in zip(judged, futures):
            answer = f.result() if f in done else ("suspicious", "judge ran out of time")  # fail closed
            for g in gs:
                g["label"], g["reason"] = answer
    for gs in skipped:
        for g in gs:
            g["unjudged"] = True
    for g in ghosts:
        if g["label"] not in ("benign", "suspicious", "injection") or (g["floor"] and g["label"] == "benign"):
            g["label"] = "suspicious"
        del g["floor"]
    return sum(map(len, skipped))


def verdict_of(ghosts: list[dict]) -> str:
    labels = {g["label"] for g in ghosts}
    return "haunted" if "injection" in labels else "uneasy" if "suspicious" in labels else "clean"


def exorcise(scan_result: dict, labeler: Labeler = rules_labeler, max_judged: int = MAX_JUDGED) -> dict:
    ghosts = scan_result["ghosts"]
    ctx = contexts(scan_result["reading"])
    for g in ghosts:
        g.setdefault("context", ctx.get(g["id"], ""))
    unjudged = judge_all(ghosts, labeler, max_judged)
    verdict = verdict_of(ghosts)
    if verdict == "clean" and scan_result.get("truncated"):
        verdict = "uneasy"  # some hidden text was never looked at

    labels = {g["id"]: g for g in ghosts}
    # Leaving out hidden text costs the reader nothing, so whatever the judge didn't get to is left out too.
    dropped = {g["id"] for g in ghosts if g["label"] != "benign" or g.get("unjudged")}
    parts = []
    for piece in scan_result["reading"]:
        g = labels.get(piece["ghost"]) if piece["ghost"] else None
        # Unknown ghost ids (truncated) are dropped. Smuggled text keeps its visible half; the hidden half is already stripped.
        if piece["ghost"] and (g is None or (g["id"] in dropped and "visible_text" not in g)):
            continue
        if piece["text"].strip():
            parts.append((piece["sep"] if parts else "") + piece["text"].strip())

    shown = sorted(ghosts, key=lambda g: g["label"] == "benign")[:MAX_SHOWN] if len(ghosts) > MAX_SHOWN else ghosts
    return {
        "schema": SCHEMA,
        **scan_result,
        "truncated": scan_result.get("truncated", False) or len(ghosts) > MAX_SHOWN,
        "ghosts": shown,
        "verdict": verdict,
        "clean_text": "".join(parts),
        "exorcised": [g["id"] for g in ghosts if g["id"] in dropped],
        "unjudged": unjudged,
    }
