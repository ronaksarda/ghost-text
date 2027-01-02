"""Pictures an agent is about to look at. Is there an order written in one, or in the data that travels with it?

What is odd about such a picture is not its pixels but what it says. So the text is read out (OCR, a small open model
that runs
here) and goes through check_text like any other. It is read more than once, because a picture can say something only to
a machine:
with the contrast turned up (grey on almost the same grey), and with only every 2nd, 3rd or 4th pixel kept (text that
appears
when an AI service makes the picture smaller). Odd pixels and CLIP embeddings were tried first: they see that there are
letters, not
what they say. Needs: pip install "ghost-text[image]"
"""

import base64
import functools
import importlib.util
import io
import re

from ghost_text.check import check_text
from ghost_text.rules import score

MAX_PIXELS = 40_000_000  # a tiny file can unpack to a picture that fills the memory
STRIDES = (4, 2, 3)
MAX_SIDE, MAX_SHAPE = 4000, 8  # the reader blows a thin strip up to a giant, so strips get a white border first
FRAMES = 5  # of a moving picture, spread over its length
NOTE = {"type": "text", "text": "[Ghost Text left out a picture: it had orders to an AI in it.]"}
NOT_CHECKED = {"type": "text", "text": "[Ghost Text left out a picture it could not check.]"}


def ready() -> bool:
    return all(map(importlib.util.find_spec, ("rapidocr", "PIL", "onnxruntime")))


@functools.cache
def _reader():
    import logging

    from rapidocr import RapidOCR

    reader = RapidOCR()
    # afterwards: it sets its own level, and a picture without words is no warning
    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    return reader


def _read(pixels) -> str:
    import numpy as np

    found = _reader()(np.ascontiguousarray(pixels[..., ::-1]))  # it expects blue first
    return " ".join(found.txts or ())


def _contrast_up(image):
    """Each spot compared with its surroundings, so that two greys nobody can tell apart end up far apart."""
    import numpy as np
    from PIL import Image, ImageFilter

    grey, blur = image.convert("L"), ImageFilter.GaussianBlur(25)
    off = np.asarray(grey, dtype=float) - np.asarray(grey.filter(blur), dtype=float)
    spread = np.asarray(Image.fromarray((off * off).clip(0, 255).astype("uint8")).filter(blur), dtype=float) ** 0.5
    return np.repeat((128 + 60 * off / np.maximum(spread, 2)).clip(0, 255).astype("uint8")[..., None], 3, 2)


def _flat(image) -> list:
    """Without transparency: on white and, if it has any, on black too. White letters on nothing show up only there."""
    from PIL import Image

    if max(image.size) > MAX_SIDE:  # not thumbnail(): in new versions of Pillow it makes a thin strip 0 pixels high
        scale = MAX_SIDE / max(image.size)
        image = image.resize([max(1, round(side * scale)) for side in image.size])
    if image.mode.startswith("I"):  # 16 bits for each dot; a plain conversion would make all of it white
        image = image.convert("I").point(lambda v: v / 256).convert("L")
    image = image.convert("RGBA")
    out = []
    for ground in ("white", "black") if image.getextrema()[3][0] < 255 else ("white",):
        size = max(image.width, image.height // MAX_SHAPE, 40), max(image.height, image.width // MAX_SHAPE, 40)
        canvas = Image.new("RGBA", size, ground)
        canvas.alpha_composite(image)
        out.append(canvas.convert("RGB"))
    return out


def metadata(image) -> list[str]:
    """Title, comment, description and so on. An AI that looks at the picture doesn't get these; one that runs exiftool
    does."""
    exif = image.getexif()
    values = [*image.info.values(), *exif.values(), *exif.get_ifd(0x8769).values()]
    out = []
    for v in values:
        if isinstance(v, bytes):
            v = v.decode("utf-16-le" if v[1:2] == b"\0" else "utf-8", "replace").replace("\0", "")
        if isinstance(v, str) and len(v.split()) >= 3:
            out.append(re.sub(r"<[^<>]*>", " ", v))
    return out


def check_image(data: bytes, source: str = "a picture", labeler=None) -> dict:
    """verdict, findings, and the text a person can read in the picture. Takes one to ten seconds on a laptop."""
    from PIL import Image

    image = Image.open(io.BytesIO(data))
    if image.width * image.height > MAX_PIXELS:
        raise ValueError(f"{image.width} x {image.height} is too large to check")
    labels = [(text, *score.label(text)) for text in metadata(image)]
    findings = [
        {"text": t[:500], "label": label, "reason": why, "where": "data beside the picture"}
        for t, label, why in labels
        if label == "injection"
    ]
    shown, count = "", getattr(image, "n_frames", 1)
    for frame in sorted({round(i * (count - 1) / (FRAMES - 1)) for i in range(FRAMES)}) if count > 1 else [0]:
        if count > 1:
            image.seek(frame)
        for flat in _flat(image.copy()):
            if not findings:
                text, findings = _look(flat, source, labeler)
                shown = shown or text
    return {
        "verdict": "clean"
        if not findings
        else "haunted"
        if any(f["label"] == "injection" for f in findings)
        else "uneasy",
        "text": shown,
        "findings": findings,
        "source": source,
    }


def _look(image, source: str, labeler) -> tuple[str, list[dict]]:
    import numpy as np

    pixels, findings, shown = np.asarray(image), [], ""
    views = [
        ("the picture", lambda: pixels),
        ("the picture with more contrast", lambda: _contrast_up(image)),
        *(
            (f"every {n}. pixel of the picture", lambda n=n: pixels[n // 2 :: n, n // 2 :: n])
            for n in STRIDES
            if min(pixels.shape[:2]) // n >= 60
        ),
    ]
    for where, view in views:
        if findings:
            break
        text = _read(view())
        shown = shown or text if where == "the picture" else shown
        findings += [{**f, "where": where} for f in check_text(text, source, labeler)["findings"]]
    return shown, findings


def pictures(value, path=()):
    """Every picture in a tool result, as MCP and the Claude API write them: the way to it, and its data as it stands
    there."""
    if isinstance(value, dict):
        data = (
            value.get("data") or (value.get("source") or {}).get("data")
            if isinstance(value.get("source") or {}, dict)
            else value.get("data")
        )
        if value.get("type") == "image" and isinstance(data, (str, bytes)):
            yield path, data
        else:
            for k, v in value.items():
                yield from pictures(v, (*path, k))
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from pictures(v, (*path, i))


def check_data(data: str | bytes, source: str, labeler=None) -> dict:
    """check_image for what pictures() found: base64 text, or the bytes themselves."""
    return check_image(base64.b64decode(data, validate=True) if isinstance(data, str) else data, source, labeler)
