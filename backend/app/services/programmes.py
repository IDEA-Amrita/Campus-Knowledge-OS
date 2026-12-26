"""Matches the way people name a programme or course to the names in the documents."""

import re
from difflib import SequenceMatcher
from itertools import pairwise

# Common names for the codes on the timetables and curricula.
ALIASES = {
    "CSE": "computer science and engineering",
    "ECE": "electronics and communication engineering",
    "EEE": "electrical and electronics engineering",
    "MEE": "mechanical engineering",
    "CIE": "civil engineering",
    "CHE": "chemical engineering",
    "AEE": "aerospace engineering",
    "ARE": "automation and robotics engineering",
    "CCE": "computer and communication engineering",
    "ELC": "electrical and computer engineering",
    "CYS": "cyber security",
    "AIE": "artificial intelligence engineering",
    "AID": "artificial intelligence and data science",
}
SHORT_CODES = {"MECH": "MEE", "CIVIL": "CIE", "CIV": "CIE", "AERO": "AEE", "CHEM": "CHE", "CYBER": "CYS", "AI": "AIE"}
_FILLER = {"and", "of", "the", "in", "with", "engineering", "programme", "program", "course", "department", "hons"}
_JOINING = {"and", "of", "the", "for", "in", "to", "with", "on", "a", "an"}


def degree_of(value: str | None) -> str | None:
    """ "B.Tech", "btech" and "BTECH" are one degree."""
    plain = re.sub(r"[^a-z]", "", (value or "").lower())
    names = {"btech": "BTech", "mtech": "MTech", "imsc": "IMSc", "integratedmsc": "IMSc", "bsc": "BSC", "msc": "MSC"}
    return names.get(plain, plain.upper() or None)


def _words(value: str) -> set[str]:
    value = re.sub(r"\b([bm])\.?\s*(tech|sc|a)\b", r"\1\2", value.lower())
    return {word for word in re.findall(r"[a-z]+", value) if word not in _FILLER}


def match_programme(name: str | None, known: dict[str, str], degree: str | None = None) -> str | None:
    """The code of the programme meant, out of {code: title}. None when nothing is close."""
    if not name:
        return None
    plain = re.sub(r"[^A-Z0-9 -]", "", name.upper()).strip()
    degree = degree_of(degree)
    if not degree and (found := re.match(r"(B ?TECH|M ?TECH|MSC|BSC|IMSC)\b\s*", plain)):
        degree, plain = degree_of(found[1]), plain[found.end() :]
    plain = SHORT_CODES.get(plain, plain)
    # The short codes belong to the B.Tech programmes; others are listed by their full name.
    if degree in (None, "BTech"):
        plain = next((code for code, full in ALIASES.items() if plain.lower() == full), plain)
        if plain in known:
            return plain
        if plain in ALIASES:
            return None  # A longer name can hold all of these words: CSE is not CSE (Cyber Security).
    wanted = _words(ALIASES.get(plain, name)) | ({degree.lower()} if degree else set())
    best: tuple[float, float, str] | None = None
    for code, title in known.items():
        words = _words(f"{title} {ALIASES.get(code, '')}")
        shared = len(wanted & words) / (len(wanted) or 1)
        rank = (shared, SequenceMatcher(None, name.lower(), title.lower()).ratio(), code)
        if shared >= 0.6 and (best is None or rank > best):
            best = rank
    return best[2] if best else None


def initials(name: str) -> set[str]:
    """Short forms of a name, with and without its joining words: "daa" for Design and Analysis of Algorithms."""
    name = re.sub("database", "data base", re.sub(r"\([^)]*\)", " ", name), flags=re.IGNORECASE)
    words = [word.lower() for word in re.findall(r"[A-Za-z]+", name)]
    main = [word for word in words if word not in _JOINING]
    return {"".join(word[0] for word in part) for part in (words, main) if len(main) >= 2}


# Everyday words that could also be the initials of a course.
_EVERYDAY = set(
    "all and any are can day did does for fri get had has have how lab labs let mon not now our sat sem she sun tell "
    "that the they this thu time today tue was wed week what when who why you".split()
)
_YEARS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "final": 4, "fifth": 5}


def course_named_in(message: str, names: list[tuple[str, str]]) -> str | None:
    """A full name or a short form such as "daa" in the message, when only one of these (name, course) pairs fits."""
    text = " ".join(re.findall(r"[a-z0-9]+", message.lower()))
    full = {name for name, _ in names if len(name) >= 8 and " ".join(re.findall(r"[a-z0-9]+", name.lower())) in text}
    if len({course for name, course in names if name in full}) == 1:
        return max(full, key=len)
    for found in re.finditer(r"\b[a-z]{3,6}\b", message.lower()):
        word = found[0]
        if word in _EVERYDAY or word.upper() in ALIASES:
            continue
        if len({course for name, course in names if word in initials(name)}) == 1:
            return word
    return None


def year_of_study(message: str) -> int | None:
    """2 for "2nd year" or "second year", unless a semester is named as well."""
    text = message.lower()
    found = re.search(rf"\b(?:([1-5])\s?(?:st|nd|rd|th)|({'|'.join(_YEARS)}))[\s-]+years?\b", text)
    if not found or re.search(r"\bsem", text):
        return None
    return int(found[1]) if found[1] else _YEARS[found[2]]


def course_score(wanted: str, code: str | None, name: str) -> float:
    """How well a course fits what was asked, from 0 to 1."""
    plain, title = " ".join(wanted.lower().split()), " ".join(name.lower().split())
    if code and re.sub(r"\s", "", wanted).upper() == code:
        return 1
    if plain == title:
        return 0.99
    if re.fullmatch(r"[a-z&]{2,6}", plain) and plain.replace("&", "") in initials(name):
        return 0.95
    asked, words = _words(plain) - {"lab", "laboratory"}, _words(title)
    written = title.split()
    # "microcontroller" is in Microcontrollers & Interfacing, and "blockchain" in Block Chain.
    forms = words | {word.removesuffix("s") for word in words} | {f"{a}{b}" for a, b in pairwise(written)}
    if asked and all(word in forms or word.removesuffix("s") in forms for word in asked):
        return 0.7 + 0.25 * len(asked) / len(words)
    ratio = SequenceMatcher(None, plain, title).ratio()
    return ratio if ratio >= 0.85 else 0
