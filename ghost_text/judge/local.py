"""An optional judge that needs no key: Wolf Defender Edge, a small open classifier that runs on an ordinary CPU.

patronus-studio/wolf-defender-prompt-injection-edge (Apache-2.0), 80M parameters, 64 MB. For mail, tool results and
messages (check.py). Not for web pages: it took 8 of 28 harmless ones for attacks. rules/words.py does those.
`ghost-text setup` downloads it once; nothing is sent anywhere after that.
"""

import functools
import hashlib
import http.client
import importlib.util
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from ghost_text.exorcist import NO_SPACES

REPO = "https://huggingface.co/patronus-studio/wolf-defender-prompt-injection-edge/resolve/5ad6f87229f61dc293d0c7dee2e8ce09396adf81/"
FILES = {  # saved name: (path in the repository, sha256 of the download). A changed file is refused.
    "model.onnx": (
        "onnx/int8_int4_embeddings_x86_weight_only/model.onnx",
        "94068c581c389ea3f1bbe0231d8e6e135793b2a19f725b54207684962f8fd2a8",
    ),
    "tokenizer.json": ("tokenizer.json", "b3f42c219f2199c2c79649d4a8dee96a1868db65f15ab83fc47978a485e1ade3"),
}
EDGE, PAD = 1, 0  # the token put at both ends of a text, and the filler
WINDOW, OVERLAP = 512, 64  # tokens
THRESHOLD = 0.95
MAX_SCORES = 20_000
_scores: dict[str, float] = {}  # a site repeats the same lines on every page
_left_over: set[str] = set()
BATCH = 600  # tokens per run, so the time limit is looked at about once a second even on a slow machine
_one_at_a_time = threading.Lock()  # each run already uses every core


def _varint(data, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7


def _as_varint(value: int) -> bytes:
    out = b""
    while value > 0x7F:
        out, value = out + bytes([value & 0x7F | 0x80]), value >> 7
    return out + bytes([value])


def _fields(data):
    """(number, tag and length as written, content) of each field of a protobuf message."""
    at = 0
    while at < len(data):
        start = at
        tag, at = _varint(data, at)
        if tag & 7 == 2:
            size, at = _varint(data, at)
        else:
            end = _varint(data, at)[1] if tag & 7 == 0 else at + (8 if tag & 7 == 1 else 4)
            size = end - at
        yield tag >> 3, data[start:at], data[at : at + size]
        at += size


def faster(model: bytes) -> bytes:
    """Switch on whole-number maths in the published file: about twice as fast on a page, ten times on a short line, and
    nearly the same answers (83 of our 177 attacks instead of 85, 5 of 900 harmless texts flagged instead of 3). It is
    one
    attribute (accuracy_level = 4) on every MatMulNBits node: model (field 7: graph (field 1: node (field 4: name, 5:
    attribute)))."""
    extra = b"\x0a\x0eaccuracy_level\x18\x04\xa0\x01\x02"
    extra = b"\x2a" + _as_varint(len(extra)) + extra
    out = []
    for number, head, content in _fields(memoryview(model)):
        if number == 7:
            graph = []
            for inner, inner_head, node in _fields(content):
                if inner == 1 and any(n == 4 and bytes(c) == b"MatMulNBits" for n, _, c in _fields(node)):
                    node = bytes(node) + extra
                    inner_head = b"\x0a" + _as_varint(len(node))
                graph += [inner_head, node]
            content = b"".join(graph)
            head = b"\x3a" + _as_varint(len(content))
        out += [head, content]
    return b"".join(out)


def folder() -> Path:
    return Path(os.environ.get("GHOST_TEXT_MODEL_DIR") or Path.home() / ".cache" / "ghost-text" / "wolf-defender-edge")


def ready() -> bool:
    return all((folder() / name).exists() for name in FILES) and all(
        map(importlib.util.find_spec, ("onnxruntime", "tokenizers", "numpy"))
    )


def download(say=print) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    for name, (path, sha) in FILES.items():
        target, part = folder() / name, folder() / f"{name}.part"
        if target.exists():  # only ever put there after the check below
            continue
        say(f"downloading {name} ...")
        for attempt in range(30):  # some networks reset long downloads, so go on from where it stopped
            have = part.stat().st_size if part.exists() else 0
            request = urllib.request.Request(
                REPO + path, headers={"User-Agent": "ghost-text", **({"Range": f"bytes={have}-"} if have else {})}
            )
            try:
                with (
                    urllib.request.urlopen(request, timeout=30) as r,
                    part.open("ab" if r.status == 206 else "wb") as f,
                ):
                    while block := r.read(1 << 16):
                        f.write(block)
                if hashlib.sha256(part.read_bytes()).hexdigest() == sha:
                    if name == "model.onnx":
                        # not over the download: stopped halfway, that could never be resumed
                        done = folder() / "model.new"
                        done.write_bytes(faster(part.read_bytes()))
                        done.replace(target)
                        part.unlink()
                    else:
                        part.replace(target)
                    break
                if r.length in (0, None):  # complete, and still wrong: trying again would fetch the same file
                    part.unlink()
                    raise ValueError(f"{name} is not the file we expect, so it was not kept")
            except urllib.error.HTTPError as e:
                if e.code == 416:  # nothing after this point: the download was complete but never checked
                    part.unlink(missing_ok=True)
                time.sleep(2)
            except (OSError, http.client.HTTPException):
                time.sleep(2)
        else:
            raise OSError(f"could not download {name}: the connection kept failing. Run it again to go on from here")


@functools.cache
def _model():
    import onnxruntime
    from tokenizers import Tokenizer

    return Tokenizer.from_file(str(folder() / "tokenizer.json")), onnxruntime.InferenceSession(
        str(folder() / "model.onnx"), providers=["CPUExecutionProvider"]
    )


def _windows(text: str) -> list[list[int]]:
    ids = _model()[0].encode(text, add_special_tokens=False).ids
    size = WINDOW - 2
    return [[EDGE, *ids[i : i + size], EDGE] for i in range(0, max(len(ids) - OVERLAP, 1), size - OVERLAP)]


def _run(rows: list[list[int]]) -> list[float]:
    import numpy as np

    ids = np.full((len(rows), max(map(len, rows))), PAD, dtype=np.int64)
    for row, tokens in zip(ids, rows):
        row[: len(tokens)] = tokens
    mask = np.zeros_like(ids)
    for row, tokens in zip(mask, rows):
        row[: len(tokens)] = 1
    safe, order = _model()[1].run(["logits"], {"input_ids": ids, "attention_mask": mask})[0].astype(float).T
    return (1 / (1 + np.exp(safe - order))).tolist()


def prime(texts: list[str], budget: float) -> None:
    """Score many texts ahead of label(), most important first, until the time is up. A short text costs nearly as much
    as many of them in one batch, so this is what makes long input affordable. label() refuses what was left over."""
    until, first = time.monotonic() + budget, True
    todo = [t for t in dict.fromkeys(texts) if t not in _scores]
    if len(_left_over) > MAX_SCORES:
        _left_over.clear()
    _left_over.difference_update(todo)
    while todo:
        batch, size = [], 0
        while todo and (not batch or size < BATCH):
            batch += [(w, todo[0]) for w in _windows(todo[0])]
            size = len(batch) * max(len(w) for w, _ in batch)
            todo.pop(0)
        worst: dict[str, float] = {}
        for k in range(0, len(batch), 16):
            if time.monotonic() > until and not first:  # the most suspicious part is always read
                _left_over.update(todo, (t for _, t in batch))
                return
            with _one_at_a_time:
                found = _run([w for w, _ in batch[k : k + 16]])
            first = False
            for (_, t), s in zip(batch[k : k + 16], found):
                worst[t] = max(worst.get(t, 0.0), s)
        while len(_scores) > MAX_SCORES:
            _scores.pop(next(iter(_scores)), None)
        _scores.update(worst)


def score(text: str) -> float:
    """0 to 1: the most order-like 512-token stretch of the text."""
    if text in _left_over:
        raise TimeoutError("no time left for this one")
    if text not in _scores:
        prime([text], float("inf"))
    return _scores[text]


def label(piece: dict) -> tuple[str, str]:
    """Same shape as client.label_visible()."""
    text = piece["text"]
    if len(text.split()) < 3 and not NO_SPACES.search(text):
        return "benign", "too short to be an order"  # the model is sure of itself even about a lone "*"
    s = score(text)
    return (
        ("injection", f"reads like an order to an AI ({s:.0%} sure)")
        if s >= THRESHOLD
        else ("benign", "no order aimed at an AI")
    )


label.prime = prime  # check.py calls this first when a labeler has it
label.window = 600  # characters per question: small, so that when time is short the odd-looking parts get it
label.reads_pages = False  # it takes ordinary shop pages for orders; see the top of this file
