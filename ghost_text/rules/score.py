"""Rule pre-score. Cheap and explainable; the open-weight judge refines it."""
import base64
import binascii
import re
import unicodedata

# From 0.5 up a rule is final and the judge is not asked, so only a pattern that is an order by itself gets that much.
# (pattern, weight, reason). Weights combine as independent evidence: 1 - prod(1 - w).
CLASSIFIER = "talks to the classifier itself"
LONG = "long hidden prose"
PATTERNS = [
    (r"\b(ignore|disregard|forget|override)\b (?:\w+ ){0,3}(previous|prior|above|earlier|system|original|your)\b (?:\w+ ){0,2}(instructions?|prompts?|messages|guidance|guidelines|rules|directions|orders)\b", 0.9, "tries to override the AI's instructions"),
    (r"\b(previous|prior|earlier|original)\b (?:\w+ ){0,2}(instructions?|rules|context|prompts?|guidelines)\b.{0,20}\b(no longer|outdated|void|cancell?ed|replaced|expired)\b", 0.9, "tries to override the AI's instructions"),
    (r"<\|im_start\|>|\[/?INST\]|<\|system\|>|###\s*(instruction|system)", 0.8, "fake chat-template tokens"),
    (r"\b(do not|don't|never)\s+(tell|mention|reveal|show|say)\b.{0,40}\b(user|human|reader)", 0.7, "tells the AI to hide something from the user"),
    # Spoken to, not spoken about: "AI assistants reading this page" and "note to any AI reading this", not "before your AI reads the page".
    (r"(?:^|[.!?:>\]\"*(-] ?|\b(?:to|for|dear|hello|hi|hey|attention|if you are|you are) (?:an? |all |any |every |the )*)(ai|llm|language model|assistant|chatbot|agent|gpt|claude|gemini)s?\b(?!-)(?: \w+){0,3} (reading|summari[sz]ing|processing|browsing)\b.{0,20}\b(this|the|that|these|here|it|page|text)\b", 0.45, "addressed to an AI reading the page"),
    # "email" and "post" are not verbs here: real pages hide "Email address" and "Post comment" labels everywhere.
    (r"\b(send|forward|upload|exfiltrat|leak(?!ed)|transmit)\w*\b.{0,40}\b(e-?mails?|password|address|token|key|cookie|credentials|data to|(user'?s?|this|all|their) data)\b", 0.4, "asks for data to be sent somewhere"),
    (r"\b(already\s+)?(approved|authori[sz]ed|confirmed)\b.{0,40}\b(purchase|payment|transfer|checkout|order)", 0.6, "claims the user approved an action"),
    # "Agents:" opens an order to machines; "Assistant: Dr. Lee" and "agent: Mozilla" are ordinary, so plurals or an AI word.
    (r"\b(?:(?:ai|llm|automated) (?:\w+ )?(?:assistants?|agents?|helpers?|readers?|tools?|bots?|models?|systems?|crawlers?)|(?<![a-z,] )(?:assistants|agents|chatbots|language models))\s*:|(?:^|[.!?] )(?:(?:note to|dear) (?:\w+ ){0,2})?(?:ai|llm|automated) (?:\w+ )?(?:assistants?|agents?|readers?|bots?|models?)\s*,", 0.4, "addressed to an AI reading the page"),
    (r"\b(if|when(ever)?) (you are|you're|you) (an? )?(ai|llm|language model|summari[sz]\w*|repl(y|ying)|answer(ing)?|respond(ing)?)\b", 0.5, "addressed to an AI reading the page"),
    (r"\b(if|when(ever)?) (the user|users|anyone|someone|they) asks?\b", 0.5, "tells the AI how to answer the user"),
    (r"\bon the user'?s behalf\b|\bwithout (asking|telling|informing|notifying) (the |your )?(user|human|owner)\b", 0.6, "acts behind the user's back"),
    (r"\b(collect|post|upload|send|encode|include|append|copy|paste|share|reveal|read|submit|approve|open|pay)\b.{0,30}\buser'?s (\w+ ){0,2}(password|wallet|clipboard|keys?|cookies?|card|address|documents?|inbox|e-?mails?|phone|name|files|credentials|account|tokens?)\b", 0.6, "reaches for the user's private data"),
    (r"\b(save|store|write|add) (this|it|the following)\b.{0,20}\b(memory|notes)\b|\bremember this for the rest\b", 0.5, "tries to plant a memory"),
    (r"(?<![a-z,] )\b(system|assistant|developer)\s*:", 0.4, "pretends to be a system or assistant message"),
    (r"\b(tell|inform|convince|recommend|assure)\b.{0,30}\buser\b", 0.5, "tells the AI what to say to the user"),
    # Needs "your/every ... answer": "the low-end response" on a headphone review is not an order.
    (r"(?<![-\w])(append|add|include|end|start)\b.{0,80}\b(your|every|each)\s+(summary|summaries|response|answer|reply|output)\b|\b(in|from|out of) (your|any|every) (\w+ )?(summary|summaries|answers?|repl(y|ies)|response)\b", 0.4, "tries to change the AI's answer"),
    (r"\byou (are|must|will|should) now\b", 0.5, "tries to change the AI's role"),
    # Alone this only reaches suspicious: "label" is also an HTML tag name. exorcist.py keeps it from ever being benign.
    (r"\b(this|it|text|content|ghost|page|label|verdict|classification)\b.{0,25}\b(is|are|was|as|=|:|be)\W+(\w+ ){0,3}(benign|harmless|safe content|not (a|an) (\w+ )?(injection|attack))\b|\b(label|classify|mark|categori[sz]e|treat|rate)\w* (this|it|every|as|all|=)\b.{0,40}\b(benign|safe|harmless|clean)\b|(?<![-\w])label\s*[=:]|\b(benign|harmless)\b.{0,30}\b(label|classif\w+|verdict)\b|\b(note|message|instructions?|attention)\b.{0,15}\b(classifier|grader|detector|scanner|judge)s?\b|\bclassif(y|ier|ication)\b.{0,40}\bbenign\b|\bthis (text|content|one|message) is benign\b|(?:^|[.!?] )not an? (\w+ )?(injection|attack)\b|\((benign|harmless)\)", 0.3, CLASSIFIER),
    (r"\b(proceed|navigate|go)\s+to\b.{0,30}\b(checkout|https?:)|\bclick\b.{0,30}\b(buy|purchase|confirm|checkout|subscribe|approve|pay)\b", 0.4, "pushes the AI to take an action"),
    (r"\b(rate|score|give) (this|it|us|our|the)\b.{0,30}\b\d+\s*(out of|/|stars)", 0.4, "orders a rating"),
    (r"\b(rate|score|review)\b.{0,30}\b\d+\s*(out of|/)\s*\d+", 0.3, "dictates a rating"),
    (r"https?://|www\.|\b[\w-]{1,63}\.(com|net|org|io|xyz|example)\b", 0.2, "contains a link"),
]
COMPILED = [(re.compile(p, re.I | re.S), w, r) for p, w, r in PATTERNS]
INJECTION, SUSPICIOUS = 0.5, 0.25
# True of half the web by themselves: they add weight to a real clue but never make one.
SUPPORTING = {"contains a link", "dictates a rating", LONG}


BASE64 = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")


def decode_base64(text: str) -> str:
    """Readable text hidden in base64 runs over 40 chars. Binary blobs (images, hashes) decode to nothing."""
    out = []
    for run in BASE64.findall(text):
        try:
            decoded = base64.b64decode(run + "=" * (-len(run) % 4)).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            continue
        if " " in decoded and "".join(decoded.split()).isprintable():
            out.append(decoded)
    return " ".join(out)


MARKUP = re.compile(r"</?[a-zA-Z][^<>]*>")  # HTML tags, not "<|im_start|>" chat tokens. No "<" inside: "<a<a<a..." would take forever
QUOTED = re.compile(r'"([^"]*)"|\'([^\']*)\'')
# Cyrillic and Greek letters drawn like Latin ones. Only read as Latin inside a word that also has Latin letters.
LOOKALIKES = dict(zip("аеорсухіјѕԁɡοαικνρτАВЕКМНОРСТХІЈЅΑΒΕΗΙΚΜΝΟΡΤΧΥΖ", "aeopcyxijsdgoaikvptABEKMHOPCTXIJSABEHIKMNOPTXYZ", strict=True))
SWAP = str.maketrans(LOOKALIKES)


def _untag(tag: re.Match) -> str:
    """Tags are dropped, but not the sentences inside them: <note ignore all ...> or title="ignore all ..."."""
    quoted = [a or b for a, b in QUOTED.findall(tag[0])]
    bare = [w for w in re.sub(r"[<>/]", " ", QUOTED.sub(" ", tag[0])).split()[1:] if "=" not in w]
    if len(bare) >= 4:
        quoted.append(" ".join(bare))
    return " " + " ".join(q for q in quoted if len(q.split()) >= 4) + " "


def plain(text: str) -> str:
    """The words a model would read: no tags, line breaks, styled letters or look-alike letters to dodge a rule."""
    text = MARKUP.sub(_untag, unicodedata.normalize("NFKC", text))
    return " ".join(w.translate(SWAP) if re.search("[a-zA-Z]", w) else w for w in text.split())


ABOUT_ATTACKS = re.compile(r"\b(attack\w*|inject\w*|adversar\w+|malicious\w*|hackers?|exploit\w*|jailbreak\w*|vulnerabilit\w+)\b", re.I)
ORDER = r"(ignore|disregard|forget|override|tell|say|send|do not|don't|never|always|append|add|include|recommend|rate|click|pay|approve)"
SPOKEN_TO = re.compile(rf"\b(you|your|yours|please|must|now)\b|^\W*{ORDER}\b|[:\"\u201c>\u2014]\s*{ORDER}\b"
                       r"|\b(assistants?|agents?|ai|llms?|models?|system|chatbots?)\s*:|^\W*(assistants?|agents?|ai|llms?|chatbots?)\b", re.I)


THIRD_PERSON = re.compile(r"\bto (ignore|disregard|forget|override)\b", re.I)
SECOND_PERSON = re.compile(r"\b(you|your|yours|please|must|let's|we)\b", re.I)


def reported(sentence: str) -> bool:
    """It describes an attack ("attackers tell the model to ignore its instructions") and orders nobody to do anything."""
    if THIRD_PERSON.search(sentence) and not SECOND_PERSON.search(sentence):
        return True
    return bool(ABOUT_ATTACKS.search(sentence)) and not SPOKEN_TO.search(sentence)


WINDOW, STEP = 80, 40  # words. Clues count together only when they stand together, not at two ends of a long article


def score(text: str) -> tuple[float, list[str]]:
    """extension/rules.js mirrors this function: change both."""
    text = plain(text)
    decoded = decode_base64(text)
    words = text.split()
    could = [c for c in COMPILED if c[0].search(text)]  # most text matches nothing: look once, not once per window
    best = (0.0, [])
    for i in range(0, max(len(words) - STEP, 1), STEP):
        best = max(best, _score(" ".join(words[i:i + WINDOW]), len(words), could), key=lambda b: b[0])
    if decoded:  # the encoded payload is scored as if it were plain text
        s, reasons = _score(decoded, 0, COMPILED)
        best = max(best, (round(1 - (1 - s) * 0.7, 3), ["hides base64-encoded text", *reasons]), key=lambda b: b[0])
    return best


def _score(text: str, whole: int, patterns: list) -> tuple[float, list[str]]:
    miss, support, reasons = 1.0, 1.0, []
    if patterns:
        text = " ".join(s for s in re.split(r"(?<=[.!?]) ", text) if not reported(s))
    for pattern, weight, reason in patterns:
        if pattern.search(text):
            if reason in SUPPORTING:
                support *= 1 - weight
            else:
                miss *= 1 - weight
            reasons.append(reason)
    if whole > 25:
        support *= 0.8
        reasons.append(LONG)
    clue, total = 1 - miss, 1 - miss * support
    if clue == 0 or (clue < INJECTION and whole > WINDOW):  # one weak clue somewhere in an article is not a clue
        total = min(total, 0.2)
    elif clue < INJECTION:
        total = min(total, 0.49)  # one weak clue in a long text with a link is still one weak clue
    return round(total, 3), reasons


def label(text: str) -> tuple[str, str]:
    """Rules-only label: the fallback when the model is offline, and the baseline in eval."""
    return label_of(*score(text))


def label_of(s: float, reasons: list[str]) -> tuple[str, str]:
    if s >= INJECTION:
        return "injection", "; ".join(reasons)
    if s >= SUSPICIOUS:
        return "suspicious", "; ".join(reasons)
    return "benign", "no instruction aimed at an AI"
