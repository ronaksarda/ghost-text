"""What a tool returned, cleaned without changing its shape: plain text, a list or dictionary, or JSON inside a string.

Used by guard.py, proxy.py and the Claude Code plugin. The plugin loads this file by itself on every tool call, so only
the
standard library is imported at the top.
"""

import datetime
import decimal
import enum
import json
import pathlib
import re
import time
import uuid

BUDGET = 0.5  # seconds of model time for one result; what doesn't fit is checked by rules
# not text, unless there is a space in it
KEEP = {"type", "url", "uri", "id", "data", "mimeType", "filePath", "file_path", "tool_use_id"}
SHORT = 15  # characters. A string this short is no order by itself


def leaves(value, path=()):
    """Every piece of text in a tool result, with the way to it."""
    if isinstance(value, (str, bytes)):
        yield path, value if isinstance(value, str) else value.decode("utf-8", "replace")
    elif isinstance(value, dict):
        for k, v in value.items():
            # an id or a link, not a sentence under that name
            if not (k in KEEP and isinstance(v, str) and re.fullmatch(r"[!-~]*", v)):
                yield from leaves(v, (*path, k))
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from leaves(v, (*path, i))


def closed(value):
    """The first thing in there we can't look into, such as an object or a generator. Numbers, dates and the like are
    fine."""
    if isinstance(value, (dict, list, tuple)):
        return next(
            (c for v in (value.values() if isinstance(value, dict) else value) if (c := closed(v)) is not None), None
        )
    plain = (
        str,
        bytes,
        int,
        float,
        complex,
        type(None),
        datetime.date,
        datetime.time,
        datetime.timedelta,
        decimal.Decimal,
        uuid.UUID,
        enum.Enum,
        pathlib.PurePath,
    )
    return None if isinstance(value, plain) else value


def put(value, path: tuple, text: str):
    """A copy with one text replaced. Everything else stays as it was: Claude Code ignores a result whose shape
    changed."""
    if not path:
        return text.encode() if isinstance(value, bytes) else text
    copy = dict(value) if isinstance(value, dict) else list(value)
    copy[path[0]] = put(copy[path[0]], path[1:], text)
    return tuple(copy) if isinstance(value, tuple) else copy


def _inside(text: str) -> list[tuple]:
    """The strings in a JSON text. Dropping a line of JSON would break it, so each string is cleaned by itself."""
    if text.lstrip()[:1] not in ("{", "["):
        return []

    def once(pairs):
        if len(dict(pairs)) < len(pairs):
            raise ValueError("a name given twice: all but the last would be lost, and never be checked")
        return dict(pairs)

    try:
        return [(path, leaf) for path, leaf in leaves(json.loads(text, object_pairs_hook=once)) if path]
    except (ValueError, RecursionError):
        return []


def _names(value):
    if isinstance(value, (dict, list, tuple)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _names(v)
    if isinstance(value, dict):
        yield from value


def _scraps(value) -> str:
    """Names and short strings in a list or dictionary: too small to check alone, but an order can be cut into them."""
    return "\n".join(
        dict.fromkeys(
            [*map(str, _names(value)), *(leaf for path, leaf in leaves(value) if path and len(leaf) <= SHORT)]
        )
    )


def clean_strangers(texts: list[str], source: str, labeler=None) -> list[tuple[str, list[str]]]:
    from ghost_text.check import check_text
    from ghost_text.rules import score, words

    inside = {n: _inside(t) for n, t in enumerate(texts)}
    pieces = [(n, None, t) for n, t in enumerate(texts) if not inside[n]] + [
        (n, path, t) for n, found in inside.items() for path, t in found if len(t) > SHORT
    ]
    small = lambda p: len(p[2]) <= 2000 and "<" not in p[2]
    short = [p for p in pieces if small(p)]
    # a long list of names and titles: once over all of it, and only if something turns up one by one
    if len(short) > 20:
        whole = check_text("\n\n".join(t for _, _, t in short), source, labeler, budget=BUDGET)
        if not whole["findings"] and not whole["unjudged_chars"]:
            pieces = [p for p in pieces if not small(p)]
    # One limit for all of it: a list of a hundred issues must not cost a hundred times as much. Odd ones get the model
    # first.
    if labeler and len(pieces) > 1:
        pieces.sort(key=lambda p: (score.score(p[2])[0], words.score(p[2][:20_000])), reverse=True)
    until, out = time.monotonic() + BUDGET, [(t, []) for t in texts]
    for n, path, text in pieces:
        left = until - time.monotonic()
        checked = check_text(text, source, labeler if left > 0 else None, budget=left)
        if checked["findings"]:
            old, bad = out[n]
            new = checked["clean_text"]
            out[n] = (
                new if path is None else json.dumps(put(json.loads(old), path, new), ensure_ascii=False),
                bad + [f["text"] for f in checked["findings"]],
            )
    for n in inside:
        if inside[n]:
            new, bad = out[n]
            scraps = check_text(_scraps(json.loads(new)), source)
            if scraps["verdict"] == "haunted":  # names can't be cut out without breaking it, so none of it is passed on
                out[n] = ("", bad + [f["text"] for f in scraps["findings"]])
    return out


def clean(value, source: str, labeler=None) -> tuple[object, list[str]]:
    """A tool result of any shape, and the texts taken out of it."""
    found = [(path, t) for path, t in leaves(value) if len(t) > SHORT]
    removed = []
    for (path, _), (new, bad) in zip(found, clean_strangers([t for _, t in found], source, labeler)):
        if bad:
            value = put(value, path, new)
            removed += bad
    if isinstance(value, (dict, list, tuple)):
        from ghost_text.check import check_text

        scraps = check_text(_scraps(value), source)
        if scraps["verdict"] == "haunted":  # names can't be cut out without breaking it, so none of it is passed on
            return type(value)(), removed + [f["text"] for f in scraps["findings"]]
    return value, removed
