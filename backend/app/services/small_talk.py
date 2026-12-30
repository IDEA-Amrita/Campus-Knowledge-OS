"""Greetings, thanks and "what can you do", answered at once. A language model has few free answers a day."""

import re

_SOMEBODY = (
    r"(?:bro+|bruh|dude|man|da|di|machan?|macha|sir|mam|ma'am|madam|buddy|friend|there|all|everyone|again|so much|a lot"
    r"|very much|a ton|bot|ai|assistant|campus os|dear|then|for (?:the |your )?(?:help|info|answer|that|this))"
)
_YOU = r"(?:you|u)"
_KINDS = (
    (
        "help",
        rf"(?:who (?:are|r) {_YOU}|what (?:are|r) {_YOU}|(?:what|wat|wht) (?:all )?(?:can|do) {_YOU} (?:do|know|answer)"
        rf"|(?:what|wat) (?:all )?can i ask(?: (?:{_YOU}|here))?|how (?:do|can|to) (?:i )?use (?:this(?: app)?|it)"
        rf"|what is this(?: app| site)?|how can {_YOU} help(?: me)?|(?:can {_YOU} )?/?help(?: me)?|features?)",
    ),
    (
        "wrong",
        rf"(?:(?:this|that|its|it's|it|(?:the|your|ur) answer|{_YOU}) (?:is |are |r |was )?)?"
        r"(?:totally |completely |so )?(?:wrong answer|wrong|incorrect|not (?:correct|right|true)|useless|bad answer"
        r"|wtf|nonsense)",
    ),
    ("how", rf"(?:how (?:are|r) {_YOU}(?: doing)?|how(?:'s| is) it going|wh?at'?s up|wassup|sup|how do {_YOU} do)"),
    ("thanks", rf"(?:thank {_YOU}|thankyou|thanku|thanks?|thx|tnx|tq|ty|much appreciated|nandri|dhanyavaad)"),
    ("bye", rf"(?:bye+(?: bye)?|good ?bye|see (?:{_YOU}|ya)(?: later| soon)?|gn|good night|cya|take care)"),
    (
        "hello",
        r"(?:hi+|he?ll?o+|hlo+|hey+|hai+|hola|yo+|namaste|namaskaram|vanakkam|good (?:morning|afternoon|evening|day)|gm"
        r"|greetings)",
    ),
    (
        "ok",
        r"(?:ok+(?:ay)?|okie|k+|fine|cool|nice|great|super|awesome|perfect|good|got it|understood|alright|sure|yes|yeah"
        r"|no|nope|nothing|hmm+|oh|sorry|wow|lol|haha+)",
    ),
)
_ONE = re.compile(rf"(?:{'|'.join(f'(?P<{name}>{words})' for name, words in _KINDS)})(?: {_SOMEBODY})*(?![\w'])")
_HAS_FINES = re.compile(r"\b(?:library|books?|overdue)\b", re.IGNORECASE)  # "Fine?" after it is about the money.
_ONLY_SIGNS = re.compile(r"[^\w]+")

_HELP = """I answer from the college's own documents and show the source of each answer. You can ask about:

- **Classes:** your timetable, the next class, free rooms, who teaches a course
- **Calendar:** holidays, working Saturdays, exam dates
- **Courses:** syllabus, credits, electives, prerequisites, how marks are split
- **Past questions:** by course, topic, unit or marks, with worked answers
- **Campus:** where things are, the shuttle, library, mess and canteen menus
- **Rules and certificates:** attendance, grades, bonafide, transcripts, fees that the pages print
- **Your class:** posted quizzes and evaluations, with a study plan for them

Short messages are fine."""
_REPLIES = {
    "help": _HELP,
    "wrong": "Sorry about that. Tell me what is wrong or ask it in other words, and I'll look again. The numbers in an"
    " answer open its sources, so you can check them.",
    "how": "I'm fine, thanks! What would you like to know?",
    "thanks": "You're welcome!",
    "bye": "Bye! Have a good day.",
    "hello": "Hi! What would you like to know?",
    "ok": "Okay. Ask me whenever you need something.",
}
SUGGESTIONS = ["When is my next class?", "Which holidays are coming?", "What is posted for this week?"]


def reply(message: str, before: str = "") -> tuple[str, list[str]] | None:
    """The reply to a message that is nothing but small talk, and what the reader could ask. "Yes" after an answer that
    asked something back is no small talk."""
    text = " ".join(re.sub(r"[^\w\s'/]", " ", message.lower().replace("\u2019", "'")).split())
    if not text:
        return ("What would you like to know?", SUGGESTIONS) if _ONLY_SIGNS.fullmatch(message.strip()) else None
    if len(text.split()) > 12:
        return None
    kinds, rest = [], text
    while rest:
        if (found := _ONE.match(rest)) is None:
            return None
        kinds.append(found.lastgroup or "")
        rest = rest[found.end() :].strip()
    kind = min(kinds, key=lambda one: [name for name, _ in _KINDS].index(one))
    if kind == "ok" and (before.rstrip().endswith("?") or ("fine" in text and _HAS_FINES.search(before))):
        return None
    said = _REPLIES[kind]
    if kind == "thanks" and "bye" in kinds:
        said += " Bye!"
    return said, SUGGESTIONS if kind in ("help", "hello", "how") else []
