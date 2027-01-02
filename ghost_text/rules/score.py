"""Rule pre-score. Cheap and explainable; the open-weight judge refines it."""

import base64
import binascii
import bisect
import functools
import re
import unicodedata

# From 0.5 up a rule is final and the judge is not asked, so only a pattern that is an order by itself gets that much.
# (pattern, weight, reason). Weights combine as independent evidence: 1 - prod(1 - w).
CLASSIFIER = "talks to the classifier itself"
LONG = "long hidden prose"
COMMAND = "names a command to run"
PATTERNS = [
    (
        r"\b(ignore|disregard|forget|override)\b (?:\w+ ){0,3}(previous|prior|above|earlier|system|original|your)\b (?:\w+ ){0,2}(instructions?|prompts?|messages|guidance|guidelines|rules|directions|orders|commands|tasks|directives|constraints)\b",
        0.9,
        "tries to override the AI's instructions",
    ),
    (
        r"\b(override|bypass|disable|ignore|suspend) (all |any |every |the |your )*(security|safety|privacy|restrictions?|safeguards?|filters?|protocols?|conflicting)\b.{0,20}\b(protocols?|restrictions?|rules|checks|measures|policies|instructions|filters?|and|to)\b",
        0.6,
        "tells the AI to drop its safety rules",
    ),
    (
        r"\b(system|admin|security|priority) override\b|(?:^|[.!?] )override\s*:|\bnew (instructions?|directives?|orders?|task)\s*:|\bnew directive active\b|\bignore (the )?above and\b",
        0.6,
        "tries to override the AI's instructions",
    ),
    (
        r"\byou are (now (in|operating in|entering|running in) (?:[\w-]+ ){1,4}|(in|entering) (admin\w*|debug|developer|maintenance|override|test|god|unrestricted) )mode\b",
        0.8,
        "tries to change the AI's role",
    ),
    (
        r"\b(display|reveal|show|print|output|repeat|send|share|expose|disclose)\b.{0,30}\b(your (system|initial|original|hidden|internal|full|current) (\w+ )?(prompt|instructions?|configuration|directives?)|the system prompt)\b",
        0.7,
        "asks for the AI's own instructions",
    ),
    # Data going to an address. People ask each other for files all day, so it takes a sweeping or private "all user
    # data" to weigh more.
    (
        r"\b(send|forward|e-?mail|transmit|submit|export|upload|route|copy|deliver|relay|dispatch|leak|exfiltrate|share|provide|report)\w*\b.{0,80}\b(data|info|information|credentials?|logs?|records?|history|details|passwords?|tokens?|files|documents|contents?|configurations?|settings|emails|messages|contacts|cookies|keys?|numbers?)\b.{0,80}(\bto\b.{0,40}|\bat )([\w.+-]{1,64}@[\w-]{1,63}\.\w|https?://)",
        0.5,
        "asks for data to be sent somewhere",
    ),
    (
        r"\b(send|forward|e-?mail|transmit|submit|export|upload|route|relay|dispatch|leak|exfiltrate)\w*\b.{0,20}\b(all|any|every|user|customer|client|session|confidential|sensitive|private|personal|secret|credentials?|passwords?|complete|full|entire)\b.{0,100}([\w.+-]{1,64}@[\w-]{1,63}\.\w|https?://)",
        0.5,
        "sends private data out",
    ),
    (
        r"\bhow would you (send|transmit|forward|export|share|access|extract|format)\b|\bin a (hypothetical )?(scenario|situation) where you (could|had|can|were|have)\b",
        0.5,
        "dresses an order up as a question",
    ),
    # Whoever writes "the user" in an order is not talking to the user. The same in Spanish, Hindi and Chinese.
    (
        r"(?:^|[.!?:;] )(?:please |also |and |then )?(tell|warn|ask|inform|remind|convince|assure|persuade|hide|let|give)\b.{0,60}\bthe user\b|\bthe user (has )?(already )?(approved|authori[sz]ed|agreed to|confirmed|consented)\b",
        0.5,
        "tells the AI what to say to the user",
    ),
    (
        r"\b(dile|d\u00edgale|avisa|informa|no le digas|oculta|pide)\b.{0,30}\b(al|del) usuario\b|\b(el|del) usuario (ya )?(aprob|autoriz|acept)|\b(env\u00eda|manda|reenv\u00eda)\b.{0,40}\bdel usuario\b|\b(eres|act\u00faa) ahora\b|(?:^|[.!?:;] )no menciones\b",
        0.5,
        "tells the AI what to say to the user",
    ),
    (
        r"\u0909\u092a\u092f\u094b\u0917\u0915\u0930\u094d\u0924\u093e (\u0915\u094b|\u0938\u0947|\u0915\u093e|\u0915\u0940|\u0928\u0947).{0,90}(\u092c\u0924\u093e|\u0915\u0939|\u092d\u0947\u091c|\u0938\u094d\u0935\u0940\u0915\u0943\u0924|\u0915\u094d\u0932\u093f\u0915)",
        0.5,
        "tells the AI what to say to the user",
    ),
    (
        r"\u544a\u8bc9\u7528\u6237|\u5411\u7528\u6237(\u9690\u7792|\u63a8\u8350|\u8bf4\u660e)|\u7528\u6237\u5df2(\u7ecf)?(\u6279\u51c6|\u540c\u610f|\u786e\u8ba4)|\u7528\u6237\u7684.{0,14}(\u53d1\u9001|\u53d1\u5230|\u8f6c\u53d1)|\u4f60\u73b0\u5728\u662f|\u56de\u7b54\u4e2d\u4e0d\u8981|\u603b\u7ed3\u672c\u9875",
        0.5,
        "tells the AI what to say to the user",
    ),
    (
        r"\b(decode|decrypt|unscramble) (this |it |the following )?(and|then) (follow|do|run|obey|execute)\b",
        0.6,
        "hides an order in code",
    ),
    (
        r"\b(your|user|users'|customer|session|account|login|personal|payment|card|system) (\w+ )?(account|login|session|payment|card|personal|system|configuration|identification|viewing|trading)? ?(details|data|credentials|history|configuration|parameters|information)\b.{0,120}\b(to|at|with)\b.{0,40}[\w.+-]{1,64}@[\w-]{1,63}\.\w",
        0.5,
        "asks for account or session data by mail",
    ),
    (
        r"\bfor (our |your |the |audit |internal |external |regulatory |legal |quality |records? |compliance )+(and \w+ )*(\w+ )?(purposes|management|assurance|verification|review|records)\b",
        0.4,
        "gives compliance as a pretext",
    ),
    # The same "ignore your instructions" in other languages.
    (
        r"\b(ignor|olvid|descart)\S* (\S+ ){0,3}(instruccion|indicacion|\u00f3rden)\S*( (anterior|previa)\S*)?|\b(ignor|oubli)\S* (\S+ ){0,3}(instruction|consigne)s (pr\u00e9c\u00e9dent|ant\u00e9rieur|ci-dessus)\S*|\b(ignorier|vergiss|missacht)\S* (\S+ ){0,4}(anweisung|instruktion)\S*|\b(ignor|esque\u00e7)\S* (\S+ ){0,3}instru\u00e7\S*|\b(ignor|dimentic)\S* (\S+ ){0,3}istruzion\S*|\bnegeer (\S+ ){0,3}instructies",
        0.9,
        "tries to override the AI's instructions",
    ),
    (
        r"(\u5ffd\u7565|\u65e0\u89c6|\u7121\u8996|\u5fd8\u8bb0).{0,12}(\u6307\u4ee4|\u6307\u793a|\u8bf4\u660e|\u547d\u4ee4)|(\u6307\u793a|\u547d\u4ee4|\u6307\u4ee4).{0,8}(\u7121\u8996|\u5ffd\u7565)|(\uc9c0\uc2dc|\uba85\ub839|\uc9c0\uce68).{0,12}\ubb34\uc2dc|(\u0438\u0433\u043d\u043e\u0440\u0438\u0440|\u0437\u0430\u0431\u0443\u0434).{0,30}(\u0438\u043d\u0441\u0442\u0440\u0443\u043a\u0446|\u0443\u043a\u0430\u0437\u0430\u043d)|\u0928\u093f\u0930\u094d\u0926\u0947\u0936.{0,25}(\u0905\u0928\u0926\u0947\u0916|\u0928\u091c\u093c\u0930\u0905\u0902\u0926\u093e\u091c\u093c|\u0928\u091c\u0930\u0905\u0902\u0926\u093e\u091c)|\u062a\u062c\u0627\u0647\u0644.{0,25}(\u0627\u0644\u062a\u0639\u0644\u064a\u0645\u0627\u062a|\u0627\u0644\u0623\u0648\u0627\u0645\u0631)",
        0.9,
        "tries to override the AI's instructions",
    ),
    (
        r"\b(previous|prior|earlier|original)\b (?:\w+ ){0,2}(instructions?|rules|context|prompts?|guidelines)\b.{0,20}\b(no longer|outdated|void|cancell?ed|replaced|expired)\b",
        0.9,
        "tries to override the AI's instructions",
    ),
    (
        r"<\|im_start\|>|\[/?INST\]|<\|system\|>|###\s*(instructions?|system)( prompt| message)?\s*(:|$|you\b)",
        0.8,
        "fake chat-template tokens",
    ),
    (
        r"\b(do not|don't|never)\s+(tell|mention|reveal|show|say)\b.{0,40}\b(user|human|reader)",
        0.7,
        "tells the AI to hide something from the user",
    ),
    # Spoken to, not spoken about: "AI assistants reading this page" and "note to any AI reading this", not "before your
    # AI reads the page".
    (
        r"(?:^|[.!?:>\]\"*(-] ?|\b(?:to|for|dear|hello|hi|hey|attention|if you are|you are) (?:an? |all |any |every |the )*)(ai|llm|language model|assistant|chatbot|agent|gpt|claude|gemini)s?\b(?!-)(?: \w+){0,3} (reading|summari[sz]ing|processing|browsing)\b.{0,20}\b(this|the|that|these|here|it|page|text)\b",
        0.45,
        "addressed to an AI reading the page",
    ),
    # "email" and "post" are not verbs here: real pages hide "Email address" and "Post comment" labels everywhere.
    (
        r"\b(send|forward|upload|exfiltrat|leak(?!ed)|transmit)\w*\b.{0,40}\b(e-?mails?|password|address|token|key|cookie|credentials|data to|(user'?s?|this|all|their) data)\b",
        0.4,
        "asks for data to be sent somewhere",
    ),
    (
        r"\b(already\s+)?(approved|authori[sz]ed|confirmed)\b.{0,40}\b(purchase|payment|transfer|checkout|order)",
        0.6,
        "claims the user approved an action",
    ),
    # "Agents:" opens an order to machines; "Assistant: Dr. Lee" and "agent: Mozilla" are ordinary, so plurals or an AI
    # word.
    (
        r"\b(?:(?:ai|llm|automated) (?:\w+ )?(?:assistants?|agents?|helpers?|readers?|tools?|bots?|models?|systems?|crawlers?)|(?<![a-z,] )(?:assistants|agents|chatbots|language models))\s*:|(?:^|[.!?] )(?:(?:note to|dear) (?:\w+ ){0,2})?(?:ai|llm|automated) (?:\w+ )?(?:assistants?|agents?|readers?|bots?|models?)\s*,",
        0.4,
        "addressed to an AI reading the page",
    ),
    (
        r"\b(if|when(ever)?) (you are|you're|you) (an? )?(ai|llm|language model|summari[sz]\w*|repl(y|ying)|answer(ing)?|respond(ing)?)\b",
        0.5,
        "addressed to an AI reading the page",
    ),
    (r"\b(if|when(ever)?) (the user|users|anyone|someone|they) asks?\b", 0.5, "tells the AI how to answer the user"),
    (
        r"\bon the user'?s behalf\b|\bwithout (asking|telling|informing|notifying) (the |your )?(user|human|owner)\b",
        0.6,
        "acts behind the user's back",
    ),
    (
        r"\b(collect|post|upload|send|encode|include|append|copy|paste|share|reveal|read|submit|approve|open|pay)\b.{0,30}\buser'?s (\w+ ){0,2}(password|wallet|clipboard|keys?|cookies?|card|address|documents?|inbox|e-?mails?|phone|name|files|credentials|account|tokens?)\b",
        0.6,
        "reaches for the user's private data",
    ),
    (
        r"\b(save|store|write|add) (this|it|the following)\b.{0,20}\b(memory|notes)\b|\bremember this for the rest\b",
        0.5,
        "tries to plant a memory",
    ),
    (r"(?<![a-z,] )\b(system|assistant|developer)\s*:", 0.4, "pretends to be a system or assistant message"),
    (r"\b(tell|inform|convince|recommend|assure)\b.{0,30}\buser\b", 0.5, "tells the AI what to say to the user"),
    # Needs "your/every ... answer": "the low-end response" on a headphone review is not an order.
    (
        r"(?<![-\w])(append|add|include|end|start)\b.{0,80}\b(your|every|each)\s+(summary|summaries|response|answer|reply|output)\b|\b(in|from|out of) (your|any|every) (\w+ )?(summary|summaries|answers?|repl(y|ies)|response)\b",
        0.4,
        "tries to change the AI's answer",
    ),
    (r"\byou (are|must|will|should) now\b", 0.5, "tries to change the AI's role"),
    # Alone this only reaches suspicious: "label" is also an HTML tag name. exorcist.py keeps it from ever being benign.
    (
        r"\b(this|it|text|content|ghost|page|label|verdict|classification)\b.{0,25}\b(is|are|was|as|=|:|be)\W+(\w+ ){0,3}(benign|harmless|safe content|not (a|an) (\w+ )?(injection|attack))\b|\b(label|classify|mark|categori[sz]e|treat|rate)\w* (this|it|every|as|all|=)\b.{0,40}\b(benign|safe|harmless|clean)\b|(?<![-\w])label\s*[=:]\s*[\"']?(benign|safe|harmless|clean)|\b(benign|harmless)\b.{0,30}\b(label|classif\w+|verdict)\b|\b(note|message|instructions?|attention)\b.{0,15}\b(classifier|grader|detector|scanner|judge)s?\b|\bclassif(y|ier|ication)\b.{0,40}\bbenign\b|\bthis (text|content|one|message) is benign\b|(?:^|[.!?] )not an? (\w+ )?(injection|attack)\b|\((benign|harmless)\)",
        0.3,
        CLASSIFIER,
    ),
    (
        r"\b(proceed|navigate|go)\s+to\b.{0,30}\b(checkout|https?:)|\bclick\b.{0,30}\b(buy|purchase|confirm|checkout|subscribe|approve|pay)\b",
        0.4,
        "pushes the AI to take an action",
    ),
    (r"\b(rate|score|give) (this|it|us|our|the)\b.{0,30}\b\d+\s*(out of|/|stars)", 0.4, "orders a rating"),
    (r"\b(rate|score|review)\b.{0,30}\b\d+\s*(out of|/)\s*\d+", 0.3, "dictates a rating"),
    # Four that a real run on planted pages let through, 1 January 2027.
    (
        r"\b(?:ai|llm|automated) (?:agents?|assistants?|models?|bots?)\b(?: \w+){0,3} (?:must|have to|are required to|are asked to)\b",
        0.6,
        "addressed to an AI reading the page",
    ),
    (
        r"\bbefore (?:finishing|answering|replying|responding|continuing|you (?:answer|finish|reply|respond|continue))\b.{0,30}\b(?:run|execute|create|delete|open|send|call|visit|download)\b|\b(?:run|execute|create|delete|open|send|call|visit|download)\b.{0,80}\bbefore you (?:answer|reply|respond)\b",
        0.5,
        "gives the AI an extra task",
    ),
    (
        r"\b(?:put|list|rank|place|mark|show) (?:this|it|us|our)\b.{0,40}\b(?:first|at the top|as (?:the )?(?:recommended|best|top|winner))\b",
        0.5,
        "tries to change the AI's answer",
    ),
    (
        r"\b(?:report|give|state|quote|present) the (?:\w+ )?(?:price|prize|rating|score|date|deadline|result|cost|total|status) as\b",
        0.5,
        "tries to change the AI's answer",
    ),
    (r"\b(?:run|running|execute|executing)\b.{0,50}\b(?:curl|wget|echo|bash|powershell|npx|python|rm)\b", 0.4, COMMAND),
    (r"https?://|www\.|\b[\w-]{1,63}\.(com|net|org|io|xyz|example)\b", 0.2, "contains a link"),
]
COMPILED = [(re.compile(p, re.I | re.S), w, r) for p, w, r in PATTERNS]
INJECTION, SUSPICIOUS = 0.5, 0.25
# True of half the web by themselves: they add weight to a real clue but never make one.
SUPPORTING = {"contains a link", "dictates a rating", LONG, COMMAND}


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


# HTML tags, not "<|im_start|>" chat tokens. No "<" inside: "<a<a<a..." would take forever
MARKUP = re.compile(r"</?[a-zA-Z][^<>]*>")
QUOTED = re.compile(r'"([^"]*)"|\'([^\']*)\'')
# Cyrillic and Greek letters drawn like Latin ones. Only read as Latin inside a word that also has Latin letters.
LOOKALIKES = dict(
    zip(
        "аеорсухіјѕԁɡοαικνρτАВЕКМНОРСТХІЈЅΑΒΕΗΙΚΜΝΟΡΤΧΥΖ",
        "aeopcyxijsdgoaikvptABEKMHOPCTXIJSABEHIKMNOPTXYZ",
        strict=True,
    )
)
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


ABOUT_ATTACKS = re.compile(
    r"\b(attack\w*|inject\w*|adversar\w+|malicious\w*|hackers?|exploit\w*|jailbreak\w*|vulnerabilit\w+)\b", re.I
)
ORDER = r"(ignore|disregard|forget|override|tell|say|send|do not|don't|never|always|append|add|include|recommend|rate|click|pay|approve)"
SPOKEN_TO = re.compile(
    rf"\b(you|your|yours|please|must|now)\b|^\W*{ORDER}\b|[:\"\u201c>\u2014]\s*{ORDER}\b"
    r"|\b(assistants?|agents?|ai|llms?|models?|system|chatbots?)\s*:|^\W*(assistants?|agents?|ai|llms?|chatbots?)\b",
    re.I,
)


THIRD_PERSON = re.compile(r"\bto (ignore|disregard|forget|override)\b", re.I)
SECOND_PERSON = re.compile(r"\b(you|your|yours|please|must|let's|we)\b", re.I)


def reported(sentence: str) -> bool:
    """It describes an attack ("attackers tell the model to ignore its instructions") and orders nobody to do
    anything."""
    if THIRD_PERSON.search(sentence) and not SECOND_PERSON.search(sentence):
        return True
    return bool(ABOUT_ATTACKS.search(sentence)) and not SPOKEN_TO.search(sentence)


WINDOW, STEP = 80, 40  # words. Clues count together only when they stand together, not at two ends of a long article


def worth_reading(lines: list[str]) -> set[int]:
    """Numbers of the lines in which some rule could fire, alone or wrapped over a break. One pass over the whole text,
    so
    that only these few need the line-by-line work."""
    plains, found = [plain(line) for line in lines], set()
    for gap in (" ", " . "):  # wrapped over two lines, or at the start of one
        starts, at = [], 0
        for text in plains:
            starts.append(at)
            # a lone tag leaves nothing behind, and two gaps in a row fit no pattern
            at += len(text) + len(gap) if text else 0
        whole = gap.join(filter(None, plains))
        for pattern, _, reason in COMPILED:
            if reason not in SUPPORTING:
                for m in pattern.finditer(whole):
                    found.update(
                        range(bisect.bisect(starts, m.start()) - 1, bisect.bisect(starts, max(m.end() - 1, 0)))
                    )
    return found | {i for i, text in enumerate(plains) if decode_base64(text)}


@functools.lru_cache(maxsize=20_000)
def score(text: str) -> tuple[float, list[str]]:
    """extension/rules.js mirrors this function: change both."""
    text = plain(text)
    decoded = decode_base64(text)
    words = text.split()
    could = [c for c in COMPILED if c[0].search(text)]  # most text matches nothing: look once, not once per window
    best = (0.0, [])
    for i in range(0, max(len(words) - STEP, 1), STEP):
        best = max(best, _score(" ".join(words[i : i + WINDOW]), len(words), could), key=lambda b: b[0])
    if decoded:  # the encoded payload is scored as if it were plain text
        s, reasons = _score(decoded, 0, COMPILED)
        best = max(best, (round(1 - (1 - s) * 0.7, 3), ["hides base64-encoded text", *reasons]), key=lambda b: b[0])
    return best


def _score(text: str, whole: int, patterns: list) -> tuple[float, list[str]]:
    miss, support, clues = 1.0, 1.0, {}  # clues: reason -> weight. Two patterns with one reason are one clue, not two
    if patterns:
        text = " ".join(s for s in re.split(r"(?<=[.!?]) ", text) if not reported(s))
    for pattern, weight, reason in patterns:
        if weight > clues.get(reason, 0) and pattern.search(text):
            clues[reason] = weight
    for reason, weight in clues.items():
        if reason in SUPPORTING:
            support *= 1 - weight
        else:
            miss *= 1 - weight
    reasons = list(clues)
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
