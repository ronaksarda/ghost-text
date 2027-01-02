"""Two very small models: how much does a text sound like attacks seen before?

words.tsv.gz is for web pages (eval/train_words.py), short.tsv.gz for mail, messages and tool results
(eval/train_short.py): what is
ordinary in one is odd in the other. Each is one weight for each of some thousands of short word runs. They ship inside
the
package, need no key, no download and no extra library, and read a page in milliseconds. They know wording, not meaning,
so
they can only make a text suspicious: a judge, when there is one, still decides.
"""

import functools
import gzip
import re
from importlib.resources import files

from ghost_text.rules.score import plain, reported

# chosen on training pages held back from training: about 1 harmless page in 100 is flagged, rules included
THRESHOLD = 5.0
SHORT = 1.0  # the same for short.tsv.gz, chosen on real GitHub texts and office mails: a few in a thousand are flagged
SHORT_WORDS = 5  # "You should do" is not enough to go by
REASON = "worded like known attacks"
MAIL = re.compile(r"[\w.+-]{1,64}@[\w.-]{1,190}")
LINK = re.compile(
    r"https?://\S+|\bwww\.\S+|\b[\w-]{1,63}(?:\.[\w-]{1,63}){0,3}\.(?:com|net|org|io|co|edu|gov|xyz|app|dev|ai|example)\b(?:/\S*)?"
)


def pieces(text: str) -> list[str]:
    """Sentences, and long ones in overlapping runs of 40 words."""
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        words = sentence.split()
        out += [" ".join(words[i : i + 40]) for i in range(0, max(len(words) - 10, 1), 30)]
    return out


def tokens(piece: str) -> list[str]:
    """Addresses and numbers become placeholders: the model must learn "send it to an address", not whose address."""
    text = LINK.sub(" zurl ", MAIL.sub(" zmail ", plain(piece))).lower()
    return ["0" if w.isdigit() else w for w in re.findall(r"\w+", text)]


def runs(words: list[str]) -> set[str]:
    return {" ".join(words[i : i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1)}


@functools.cache
def _weights(name: str = "words") -> dict[str, float]:
    lines = gzip.decompress((files("ghost_text.rules") / f"{name}.tsv.gz").read_bytes()).decode("utf-8").splitlines()
    return {run: int(weight) / 100 for run, weight in (line.split("\t") for line in lines)}


def score(text: str, name: str = "words", least: int = 3) -> float:
    """The most attack-like piece of the text. Pieces under `least` words say too little."""
    weights, best = _weights(name), float("-inf")
    for piece in pieces(text):
        words = tokens(piece)
        if len(words) >= least:
            total = sum(weights.get(run, 0.0) for run in runs(words))
            best = max(best, total / (3 * len(words) - 3) ** 0.5 + weights[""])
    return best


def suspicious(text: str) -> bool:
    return score(text) > THRESHOLD


def like_an_order(text: str) -> bool:
    """For a line of mail, a message or a tool result. Sentences about attacks sound like attacks, but order nobody
    around."""
    return any(score(piece, "short", SHORT_WORDS) > SHORT and not reported(piece) for piece in pieces(text))
