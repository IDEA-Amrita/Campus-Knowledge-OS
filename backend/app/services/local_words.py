"""Malayalam and Tamil question words in English letters, put into English: "os quiz eppozha" is "when is os quiz".

Only words that mean nothing in English are listed. The readers still have to know every other word of the message, so
a word that is missing here only means that a language model reads the message instead.
"""

import re

_ASKING = {
    "what is": "enthaanu enthanu endhanu enthaa entha endha enthu enna ennada ennathu",
    "when is": "eppozhaanu eppozhanu eppozha epozha epozhanu eppol epol eppo epo eppa eppodhu eppodu",
    "where is": "evideyaanu evideyanu evideya evide evdeya evde evidya enga engey engae",
    "who is": "aaraanu aaranu aara aaru yaaru yaar yaru",
    "how many": "ethra ethrayaanu ethrayanu ethraya etra evlo evlov evvalavu ethana ethanai",
    "which": "ethaanu ethanu ethaa edhu ethu",
    "how is": "engane enganeyaanu enganeya epdi eppadi",
    "is there": "undo indo undakumo undaakumo irukka iruka irukkaa irukkuma",
}
_PLAIN = {
    "tomorrow": "naale nale naalaiku nalaiku nalaikku naalai nalai",
    "today": "innu inniku innaiku innikku",
    "yesterday": "innale nethu",
    "now": "ippo ippol ipo ippa",
    "my": "ente nte ennoda enoda",
    "our": "njangalude nammude namma nammalude engaloda",
    "i": "enikk enikku enik enaku enakku njan naan",
    "we": "njangal njangalkk njangalkku nammal namakku",
    "need": "venam venum vendum",
    "teaches": "padippikkunnath padippikunne padippikkunne edukkunnath edukunne edukkunne edukkuraru edukuraru",
    "tell me": "parayu parayamo sollu sollunga",
    "": "aanu aan aano aagum aakum aavum aagumo aakumo da machane machaa mwone mone chetta",
}
_ASKED = {word: phrase for phrase, words in _ASKING.items() for word in words.split()}
_MEANS = {word: plain for plain, words in _PLAIN.items() for word in words.split()}
# These are English words as well, or parts of other questions.
_LAST = {"undo", "indo"}
WORDS = frozenset({*_ASKED, *_MEANS, "pinne", "nadakkum", "varum", "thudangum"})


_VERBS = set("start starts begin begins end ends open opens close closes over nadakkum varum thudangum".split())
# "Canteen ippo undo" asks whether it is open.
_OPEN = re.compile(
    r"(?P<place>(?:the )?(?:(?:main|it|mba|night|central) )?"
    r"(?:canteen|library|mess|gym|pool|clinic|bank|cafe|store|shop|sopanam|prasada|samudra))"
    r"(?: (?P<when>now|today|tomorrow|on \w+))?"
)


def clauses(message: str) -> list[str]:
    """The questions of a message in English, or nothing when it has no such words."""
    words = re.findall(r"[^\s,?!]+", message.lower())
    asked = [n for n, word in enumerate(words) if word.strip(".") in _ASKED]
    # "Canteen undo ippo" has the question word before the last.
    ends = {"and", "or", "pinne", *_MEANS}
    asked = [n for n in asked if words[n] not in _LAST or n == len(words) - 1 or words[n + 1] in ends]
    known = [word for word in words if word.strip(".") in _MEANS and word not in ("da", "aan")]
    if not asked and not known:
        return []
    if not asked:
        return [_english(words)]
    found = []
    if asked[0] == 0:
        for place, start in enumerate(asked):
            end = asked[place + 1] if place + 1 < len(asked) else len(words)
            found.append((words[start], words[start + 1 : end]))
    else:
        start = 0
        for end in asked:
            # "Mid term eppo start aagum and end sem eppo": the verb still belongs to the question before.
            verbs = next((n for n in range(start, end) if words[n] not in _VERBS and words[n] not in _MEANS), end)
            if found and start < verbs < end and words[verbs] in ("and", "pinne"):
                found[-1] = (found[-1][0], [*found[-1][1], *words[start:verbs]])
                start = verbs
            found.append((words[end], words[start:end]))
            start = end + 1
        found[-1] = (found[-1][0], [*found[-1][1], *words[start:]])
    said = []
    for asks, rest in found:
        text = re.sub(r"^(?:and|also|pinne) | (?:and|also|pinne)$", "", _english(rest)).strip()
        phrase = _ASKED[asks.strip(".")]
        if phrase == "is there" and (opened := _OPEN.fullmatch(text)):
            phrase, text = "is", f"{opened['place']} open {opened['when'] or ''}".strip()
        phrase = "who" if phrase == "who is" and text.endswith(" teaches") else phrase
        text = re.sub(r"^(.+) teaches$", r"teaches \1", text)
        said.append(f"{phrase} {text}".strip())
    return said


def _english(words: list[str]) -> str:
    text = " ".join(filter(None, (_MEANS.get(word.strip("."), word) for word in words)))
    return re.sub(r"^(?:i |we )?(.+?) need\b(?: (?=and\b))?", r"\1 ", text).strip()  # "Enikk os syllabus venam".
