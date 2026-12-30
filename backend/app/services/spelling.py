"""Slips of the keyboard: "last shutlte" is "last shuttle".

A word is changed only when it is no English word that people use, no document prints it, it is nobody's name, and one
of the words that students ask with (app/campus/asked.txt) is a slip or two away. The English words in words.txt are
those of the embedding model's vocabulary, the common ones first.
"""

import re
from collections.abc import Callable, Collection, Iterable, Iterator
from functools import lru_cache
from pathlib import Path

from app.services import local_words, plain_words
from app.services.programmes import ALIASES
from app.services.vocabulary import Vocabulary

LONGEST = 60  # Words. A longer message is a pasted text.
_COMMON = 9000  # Of the English words. The others are often a slip for one that students use.
_FOLDER = Path(__file__).parents[1] / "campus"
_ENGLISH = {word: place for place, word in enumerate((_FOLDER / "words.txt").read_text(encoding="utf-8").split())}
_ASKED = {
    word: place
    for place, word in enumerate(re.sub(r"(?m)^#.*$", "", (_FOLDER / "asked.txt").read_text(encoding="utf-8")).split())
}
_SMALL = frozenset("a an as at be by do he if in is it me my no of on or os so to up us we ai cn ml".split())
_CONTRACTED = frozenset(
    """dont doesnt didnt cant couldnt wouldnt shouldnt isnt arent wasnt werent hasnt havent wont ive ill youre theyre
    whats wheres whos hows lets thats theres whens cannot gonna wanna gotta dunno okie yep nope yeah nah pls plz bro
    bruh haha lol omg btw asap idk""".split()
)
# Common words that a dropped or a wrong letter makes of others.
_MISTAKEN = {
    "cga": "cgpa", "cgp": "cgpa", "hal": "hall", "hals": "halls",
    "fee": "free", "form": "from", "weak": "week", "weaks": "weeks", "were": "where", "here": "where", "wear": "where",
    "our": "hour", "ours": "hours", "lat": "last", "list": "last", "lost": "last", "tie": "time", "ties": "times",
    "rom": "room", "roms": "rooms", "boo": "book", "mass": "mess", "miss": "mess", "less": "mess", "lap": "lab",
    "hat": "what", "hen": "when", "know": "now", "bug": "bus", "but": "bus", "star": "start",
    "stars": "starts", "data": "date", "men": "menu", "mean": "menu", "net": "next", "text": "test", "rest": "test",
    "tent": "test", "unite": "unit", "united": "units", "past": "pass", "pages": "papers",
    "dies": "dues", "moore": "more", "brake": "break", "principle": "principal", "mine": "mini", "ben": "been",
    "lad": "lab",
    "hose": "whose", "mark": "marks", "grate": "grade", "pat": "past", "clash": "class", "glass": "class",
    "fin": "fine", "fines": "fine", "tow": "two", "dead": "dean", "deal": "dean", "loose": "lose",
    "man": "main", "bat": "batch", "bath": "batch", "cook": "book", "look": "book", "looks": "books",
}  # fmt: skip
_SHORTHAND = [word for word in plain_words.WRITTEN if len(word) > 3]  # "Tmrw" can be mistyped as well.
_LONG_CONTRACTED = [word for word in _CONTRACTED if len(word) > 3]
_ENDINGS = ("s", "es", "ed", "ing", "er", "ers", "ly")
_VOWELS = frozenset("aeiou")
_SLOTS = re.compile(r"\b(?:slots?|rooms?|class\w*|time|hours?|now|today|tomorrow|periods?|labs?|am i|are we)\b", re.I)
# The letters beside each letter on the keyboard.
_BESIDE = dict(
    zip(
        "qwertyuiopasdfghjklzxcvbnm",
        """wa qeas wrsd etdf ryfg tugh yihj uojk ipkl ol qwsz awedxz serfcx drtgvc ftyhbv gyujnb huikmn jiolm kop asx
        zsdc xdfvsk cfgb vghn bhjm njk""".split(),
        strict=True,
    )
)
_WORD = re.compile(r"(?<![\w@./'&+-])[A-Za-z]{3,20}(?![\w@/'&+-]|\.\w)")
_TITLED = re.compile(r"\b(?:dr|mr|mrs|ms|prof|professor|smt|shri|sri)\b\.? *(?:[a-z]\b\.? *)*", re.I)


def _far(typed: str, meant: str, strict: bool = False) -> float:
    """How many slips it takes to type one word for the other. A doubled letter is half a slip."""
    before: list[float] = []
    rows = [float(place) for place in range(len(meant) + 1)]
    for i, a in enumerate(typed, 1):
        row = [float(i)]
        for j, b in enumerate(meant, 1):
            alike = b in _BESIDE[a] or (not strict and a in _VOWELS and b in _VOWELS)
            best = rows[j - 1] + (0 if a == b else 1 if alike else 1.5)
            best = min(best, rows[j] + (0.5 if i > 1 and typed[i - 2] == a else 1))
            best = min(best, row[j - 1] + (0.5 if j > 1 and meant[j - 2] == b else 1))
            if i > 1 and j > 1 and a == meant[j - 2] and typed[i - 2] == b:
                best = min(best, before[j - 2] + 1)
            row.append(best)
        before, rows = rows, row
    return rows[-1]


def _starts_alike(typed: str, meant: str) -> bool:
    """The first letter is seldom wrong."""
    first, other = typed[0], meant[0]
    return first == other or typed[1::-1] == meant[:2] or other in _BESIDE[first] or typed in (meant[1:], meant[:-1])


def _is_form(word: str, bases: Collection[str]) -> bool:
    """ "Hostels" is another form of "hostel" and no slip."""
    for end in _ENDINGS:
        base = word.removesuffix(end)
        if base == word or len(base) < 3 or (end == "s" and base.endswith("s")):
            continue
        if (end == "es" and not re.search(r"(?:[sxzo]|[cs]h)$", base)) or (end not in ("s", "ly") and base[-1] == "e"):
            continue  # "Electivees" is no plural.
        if base in bases or (end != "s" and f"{base}e" in bases):
            return True
    return False


def _near(word: str, known: Iterable[str], limit: float, strict: bool = False) -> Iterator[tuple[float, str]]:
    for other in known:
        # In a word of three letters, another letter makes another word.
        short = len(word) == 3 and len(other) == 3 and sorted(word) != sorted(other)
        if abs(len(other) - len(word)) <= 2 and not short and _starts_alike(word, other):
            cost = _far(word, other, strict)
            if cost <= limit and not (word == other[:-1] and other[-1] == "s" and len(word) > 4):
                yield cost, other


def _one_away(word: str) -> set[str]:
    letters = "abcdefghijklmnopqrstuvwxyz"
    cuts = [(word[:place], word[place:]) for place in range(len(word) + 1)]
    return {
        *(a + b[1:] for a, b in cuts if b),
        *(a + b[1] + b[0] + b[2:] for a, b in cuts if len(b) > 1),
        *(a + c + b[1:] for a, b in cuts if b for c in letters),
        *(a + c + b for a, b in cuts for c in letters),
    }


@lru_cache(maxsize=1)
def _bones() -> dict[str, list[str]]:
    """ "Hstl" and "smstr" are written without the vowels."""
    bones: dict[str, list[str]] = {}
    for word in _ASKED:
        bare = _bare(word)
        if len(_single(bare)) > 2 and len(bare) * 2 >= len(word) > 3:
            bones.setdefault(_single(bare), []).append(word)
    return bones


def _boned(word: str) -> str | None:
    if _VOWELS & set(word):
        return None
    full = _bones().get(_single(word), [])
    return min(full, key=lambda other: (_far(word, _bare(other)), len(other)), default=None)


def _bare(word: str) -> str:
    return word[0] + re.sub(r"[aeiou]", "", word[1:])


def _single(word: str) -> str:
    return re.sub(r"(.)\1+", r"\1", word)


def meant(typed: str, words: Vocabulary | None = None, names: Collection[str] = (), local: bool = False) -> str | None:
    """What a word was meant to be, or None when it is right or could be anything."""
    word = re.sub(r"(.)\1\1+", r"\1\1", typed.lower())  # "Clsss" and "pleaseee".
    if word in plain_words.WRITTEN and len(word) > 3:
        return plain_words.WRITTEN[word]
    if word != typed.lower() and (known := {word, _single(word)} & (_ASKED.keys() | local_words.WORDS)):
        return word if word in known else _single(word)
    if _is_right(word, words, names) or word in _ENGLISH:
        return None
    if len(word) > 4 and word.endswith("in") and {f"{word}g"} & (_ASKED.keys() | _ENGLISH.keys()):
        return f"{word}g"  # "Talkin" and "goin".
    if words and (printed := words.printed.get(word, 0)):
        # Some pages print slips as well. A doubled or a missing double letter is hardly ever another word.
        found = list(_near(word, _ASKED, 0.5)) if printed < 10 else []
        swapped = _near(word, _ASKED, 1) if printed < 3 and len(word) > 3 else ()
        return _best(word, found or [one for one in swapped if sorted(one[1]) == sorted(word)])
    if full := _boned(word):
        return full
    limit = 1 if len(word) < 6 or local else 1.5 if len(word) < 8 else 2 if len(word) == 8 else 2.5
    found = list(_near(word, _ASKED, limit))
    found += _near(word, _LONG_CONTRACTED, limit)
    found += [(cost + 0.25, other) for cost, other in _near(word, local_words.WORDS, limit) if len(other) > 3]
    found += [(cost + 0.25, plain_words.WRITTEN[other]) for cost, other in _near(word, _SHORTHAND, min(limit, 1))]
    found += _near(word, names, 1 if len(word) > 4 else 0.5)
    if words and len(word) > 5 and not local:
        found += [(cost + 0.25, other) for cost, other in _near(word, words.courses - _ASKED.keys(), min(limit, 1.5))]
    if words and len(word) > 6 and not local:
        others = {
            other
            for other in _one_away(word) - _ASKED.keys() - words.names
            if words.printed.get(other, 0) >= 10 or _ENGLISH.get(other, _COMMON) < _COMMON
        }
        found += [(cost + 0.5, other) for cost, other in _near(word, others, 1)]
    if len(word) > 4 and not local and min(found, default=(9.0, ""))[0] > 1 and (parted := _parted(word)):
        return parted
    return _best(word, found)


def _is_right(word: str, words: Vocabulary | None, names: Collection[str]) -> bool:
    if len(word) < 3 or word in _ASKED or word in _CONTRACTED or word in names:
        return True
    if word in local_words.WORDS or word in plain_words.WRITTEN or word.upper() in ALIASES:
        return True
    return _is_form(word, _ASKED) or bool(words and (word in words.names or word in words.courses))


def _perhaps(typed: str, words: Vocabulary | None, names: Collection[str]) -> str | None:
    """ "Tome", "cass" and "pol" are words as well, though a student more likely means time, class and pool."""
    word = typed.lower()
    if _is_right(word, words, names) or _ENGLISH.get(word, _COMMON) < _COMMON:
        return None
    printed = words.printed.get(word, 0) if words else 0
    if printed >= 30:
        return None
    return _boned(word) or _best(word, _near(word, _ASKED, 1, strict=word in _ENGLISH))


def _best(typed: str, found: Iterable[tuple[float, str]]) -> str | None:
    """The nearest word. Of two that are equally near: the same letters, a letter left out, a wrong letter, a letter
    too much, and then the more common word."""

    def order(one: tuple[float, str]) -> tuple[float, int, bool, int, int]:
        cost, word = one
        change = 0 if sorted(word) == sorted(typed) else 1 if _inside(typed, word) else 3 if _inside(word, typed) else 2
        return cost, change, word[0] != typed[0], _ASKED.get(word, len(_ASKED)), _ENGLISH.get(word, len(_ENGLISH))

    return min(found, key=order, default=(0, None))[1]


def _inside(short: str, long: str) -> bool:
    """Whether the letters of one word are all in the other, in the same order."""
    letters = iter(long)
    return all(letter in letters for letter in short)


def _parted(word: str) -> str | None:
    """ "Nextclass" lacks the space."""
    for place in range(len(word) - 2, 1, -1):
        first, second = word[:place], word[place:]
        if (first in _ASKED or first in _SMALL) and (second in _ASKED or second in _SMALL):
            return f"{first} {second}"
    return None


def corrected(message: str, words: Vocabulary | None, names: Collection[str] = ()) -> str:
    """The message with its slips put right. "names" are the abbreviations of the reader's courses."""
    local = bool(local_words.clauses(message))
    return _changed(message, lambda word: meant(word, words, names, local))


def guesses(typed: str, words: Vocabulary | None, names: Collection[str] = ()) -> Iterator[str]:
    """Other readings of a message, the likelier ones first, for when nothing is known about it as it is."""
    message = corrected(typed, words, names)
    if message != typed:
        yield typed  # "Acn syllabus" is about a course of another department, and no slip for "can".
    odd = _changed(message, lambda word: _perhaps(word, words, names))
    if odd != message:
        yield odd
    places = [(found, _others(found[0].lower(), words, names)) for found in _WORD.finditer(typed)]
    # "Fee" is a word that students need as well: "fee slots today", but "pool fee".
    slots = _SLOTS.search(typed) is not None
    places = [(found, others) for found, others in places if others and (slots or found[0].lower() != "fee")]
    if len(places) > 4 or len(message.split()) > LONGEST:
        return  # So many unknown words are no slips.
    for turn in range(2):
        for found, others in places:
            if len(others) > turn:
                before, after = typed[: found.start()], typed[found.end() :]
                guessed = f"{corrected(before, words, names)}{others[turn]}{corrected(after, words, names)}"
                if guessed not in (odd, message):
                    yield guessed


def _others(word: str, words: Vocabulary | None, names: Collection[str]) -> list[str]:
    """What else a word may have been: "tale" is "take" or "table", and "ramrja" is somebody's name."""
    if word in _MISTAKEN:
        return [_MISTAKEN[word]]
    if _is_right(word, words, names):
        return []
    first, english = meant(word, words, names), word in _ENGLISH
    near = list(_near(word, _ASKED, 1 if len(word) < 5 else 1.5, strict=english))
    if words and not english and words.printed.get(word, 0) < 3:
        near += [(cost + 0.25, name) for cost, name in _near(word, names, 1)]
        near += [(cost + 0.25, name) for cost, name in _near(word, words.names, 1) if len(word) > 3]
    others: list[str] = []
    while near and len(others) < 2:
        best = _best(word, near)
        near = [one for one in near if one[1] != best]
        if best and best != first:
            others.append(best)
    return others


def _changed(message: str, right: Callable[[str], str | None]) -> str:
    if len(message.split()) > LONGEST:
        return message
    people = {found.end() for found in _TITLED.finditer(message)}  # "Dr. Rakhi" is a name in any case.
    return _WORD.sub(lambda found: (found.start() not in people and right(found[0])) or found[0], message)
