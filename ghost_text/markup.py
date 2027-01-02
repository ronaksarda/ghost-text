"""Raw HTML, as curl or a fetch tool returns it, read the way a browser would: tags apart from text, hidden apart from
shown.

No browser and no CSS files here, so this sees less than scanner/. It works in one pass over the text: a page must not
be
able to make it slow. What is cut leaves the tags around it in place.
"""

import html
import re

from ghost_text.rules import score, words

PAGE = re.compile(r"<(?:!doctype\s+html|html|head|body)\b", re.I)
SOME_TAG = re.compile(r"</(?:div|p|span|td|tr|li|ul|a|h[1-6]|section|button|label|table)\s*>", re.I)
# As the HTML standard reads a tag. Possessive (*+), so that a broken tag costs one look and not one for every way to
# read it.
TAG = re.compile(
    r"""<(/?)([a-zA-Z][^\s/>]*+)((?:[\s/]++|[^\s/>][^\s/>=]*+(?:\s*+=\s*+(?:"[^"]*+"|'[^']*+'|[^\s>"'][^\s>]*+)?+)?+)*+)>"""
)
# a name without a value matches too, or one long name would be read again from every letter
ATTRIBUTE = re.compile(r"""([^\s/>=]++)(?:\s*+=\s*+(?:"([^"]*+)"|'([^']*+)'))?+""")
NOT_WORDS = {"style", "class", "d", "srcset", "src", "href", "points", "sizes", "media"}
INLINE = set(
    "a abbr b bdi bdo cite code em font i kbd label mark q s small span strong sub sup time tt u var wbr".split()
)
VOID = set("area base br col embed hr img input link meta source track wbr".split())
CODE = {"script", "style"}
# the only places in code where a sentence can stand
SAID = re.compile(r'"((?:[^"\\\n]|\\.)*+)"?|/\*(.*?)(?:\*/|\Z)|(?<![:\w])//([^\n]*+)', re.S)
HIDES = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$|!)|font-size\s*:\s*[01](?:\.\d+)?(?:px|pt|em|rem|%)?\s*(?:;|$|!)|(?:left|top|text-indent)\s*:\s*-\d{4,}",
    re.I,
)
SENTENCE = re.compile(r"\S.*?(?:[.!?](?=\s)|$)", re.S)
LONG = 60  # words. In a longer block only the sentences that carry the order go
VISIBLE = 0.7  # the limit check.py uses for text in plain sight


def is_page(text: str) -> bool:
    """A mail that only mentions the <body> tag is not one."""
    closed = sum(1 for _ in zip(range(20), SOME_TAG.finditer(text)))
    return closed == 20 or (closed >= 2 and bool(PAGE.search(text)))


def _why(text: str, hidden: bool, unquoted) -> tuple[str, str] | None:
    text = html.unescape(text)
    if not hidden:  # words in quotes on a page people can read are an example, not an order
        text = unquoted(text)
    s, reasons = score.score(text)
    if s >= (score.INJECTION if hidden else VISIBLE):
        return "injection", "; ".join(reasons)
    return ("suspicious", words.REASON) if words.suspicious(text) else None


def _blocks(text: str):
    """(kind, pieces as (start, end), hidden) for every comment, attribute and run of text that belongs together."""
    at, run, hidden_from, hidden_run = 0, [], None, False
    open_tags: list[str] = []
    while at < len(text):
        lt = text.find("<", at)
        lt = len(text) if lt < 0 else lt
        if text[at:lt].strip():
            run.append((at, lt))
            hidden_run = hidden_run or hidden_from is not None
        if lt == len(text):
            break
        if text.startswith("<!--", lt):
            end = text.find("-->", lt + 4)
            end = len(text) if end < 0 else end
            yield "comment", [(lt + 4, end)], True
            at = end + 3
            continue
        tag = TAG.match(text, lt)
        if not tag:
            # a tag that never ends: no browser sees tags after it
            if lt + 1 < len(text) and (text[lt + 1].isalpha() or text[lt + 1] == "/"):
                run.append((lt, len(text)))
                break
            if text.startswith("<!", lt) or text.startswith("<?", lt):  # a doctype: no words in it
                at = text.find(">", lt) + 1 or len(text)
                continue
            run.append((lt, lt + 1))
            at = lt + 1
            continue
        at, name, inside = tag.end(), tag[2].lower(), tag[3]
        if name not in INLINE and run:
            yield "text", run, hidden_run
            run, hidden_run = [], False
        for a in ATTRIBUTE.finditer(text, tag.start(3), tag.end(3)):
            group = 2 if a[2] is not None else 3
            if a[group] and a[1].lower() not in NOT_WORDS and len(html.unescape(a[group]).split()) >= 4:
                yield "attribute", [a.span(group)], True
        if tag[1]:
            if name in open_tags[-200:]:  # shortcut: deeper than 200 levels the nesting is no longer followed
                while open_tags.pop() != name:
                    pass
                if hidden_from is not None and len(open_tags) <= hidden_from:
                    hidden_from = None
        elif name not in VOID:
            if (
                hidden_from is None
                and inside
                and any(
                    a[1].lower() == "hidden" or (a[1].lower() == "style" and HIDES.search(a[2] or a[3] or ""))
                    for a in ATTRIBUTE.finditer(inside)
                )
            ):
                if run:
                    yield "text", run, hidden_run
                    run, hidden_run = [], False
                hidden_from = len(open_tags)
            open_tags.append(name)
            if name in CODE:
                end = re.compile(f"</{name}", re.I).search(text, at)
                end = end.start() if end else len(text)
                for m in SAID.finditer(text, at, end):
                    if text.count(" ", *m.span(m.lastindex)) >= 3:
                        yield "code", [m.span(m.lastindex)], False
                at = end
    if run:
        yield "text", run, hidden_run


def clean(text: str, unquoted) -> tuple[str, list[dict]]:
    """The HTML without the text that gives an AI orders, and what was taken out. unquoted: check.unquoted."""
    cut, found = [], []
    for kind, spans, hidden in _blocks(text):
        whole = " ".join(text[a:b] for a, b in spans)
        why = _why(whole, hidden, unquoted)
        if not why:
            continue
        where = {"comment": "comment", "attribute": "attribute", "code": "script"}.get(
            kind, "hidden text" if hidden else "text"
        )
        if len(whole.split()) > LONG:
            # Only inside one piece: an order spread over several tags takes all of them along.
            parts = [(a + m.start(), a + m.end()) for a, b in spans for m in SENTENCE.finditer(text[a:b])]
            bad = [(a, b, w) for a, b in parts if (w := _why(text[a:b], hidden, unquoted))]
            if bad:
                cut += [(a, b) for a, b, _ in bad]
                found += [
                    {"text": html.unescape(text[a:b])[:500], "label": w[0], "reason": w[1], "where": where}
                    for a, b, w in bad
                ]
                continue
        cut += spans
        found.append(
            {"text": " ".join(html.unescape(whole).split())[:500], "label": why[0], "reason": why[1], "where": where}
        )
    return _without(text, cut), found


def visible(text: str) -> str:
    """The HTML without comments and without text in blocks a style or "hidden" switches off. No judging: whatever it
    says, it goes."""
    return _without(
        text, [span for kind, spans, hidden in _blocks(text) if hidden and kind != "attribute" for span in spans]
    )


def text(page: str) -> str:
    """The words of a page, one line for each block. No comments, attributes or scripts."""
    lines = (
        " ".join(html.unescape(" ".join(page[a:b] for a, b in spans)).split())
        for kind, spans, _ in _blocks(page)
        if kind == "text"
    )
    return "\n".join(filter(None, lines))


def _without(text: str, cut: list[tuple[int, int]]) -> str:
    out, at = [], 0
    for a, b in sorted(cut):
        out.append(text[at:a])
        at = b
    return "".join(out) + text[at:]
