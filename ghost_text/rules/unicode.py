"""Invisible Unicode: decode tag smuggling, ignore legitimate uses."""

import re
import unicodedata

ZERO_WIDTH = "\u200b\u200c\u200d\u200e\u200f\u2060\u2061\u2062\u2063\u2064\ufeff"
BIDI = "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
TAGS = re.compile("[\U000e0000-\U000e007f]")
_region = lambda code: "".join(chr(0xE0000 + ord(c)) for c in code)
# England, Scotland, Wales
FLAGS = re.compile("\U0001f3f4(?:" + "|".join(map(_region, ("gbeng", "gbsct", "gbwls"))) + ")\U000e007f")
RTL_LETTERS = re.compile("[֐-ࣿ]")


def decode_tags(text: str) -> str:
    """Unicode tag characters U+E0020..U+E007E map 1:1 to printable ASCII ("ASCII smuggling")."""
    return "".join(chr(ord(c) - 0xE0000) for c in TAGS.findall(FLAGS.sub("", text)) if 0x20 <= ord(c) - 0xE0000 <= 0x7E)


def drop_tags(text: str) -> str:
    """Without tag characters, but with the three flags that need them."""
    return "".join(
        part if FLAGS.fullmatch(part) else TAGS.sub("", part) for part in re.split(f"({FLAGS.pattern})", text)
    )


def _emoji(ch: str) -> bool:
    return unicodedata.category(ch) == "So" or ch == "️" or 0x1F3FB <= ord(ch) <= 0x1F3FF


def suspicious_invisibles(text: str) -> list[str]:
    """Invisible characters that aren't explained by emoji joining or right-to-left script."""
    text, rtl = FLAGS.sub("", text), bool(RTL_LETTERS.search(text))
    found = []
    for i, ch in enumerate(text):
        if TAGS.match(ch):
            found.append(ch)
        elif ch == "\u200d" and 0 < i < len(text) - 1 and _emoji(text[i - 1]) and _emoji(text[i + 1]):
            continue  # emoji ZWJ sequence, e.g. a family emoji
        elif ch in "\u200e\u200f" + BIDI and rtl:
            continue  # direction marks in Arabic/Hebrew text
        elif ch in ZERO_WIDTH + BIDI:
            found.append(ch)
    return found


def strip_invisibles(text: str) -> str:
    return drop_tags("".join(c for c in text if c not in ZERO_WIDTH + BIDI))
