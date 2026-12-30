"""Matches the way people name a programme or course to the names in the documents."""

import re
from collections.abc import Iterable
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


# The degree in front of a code such as MTECH-VLSI-DESIGN, how it is written, and how people write it.
DEGREES = {
    "IMSC": (
        "Integrated M.Sc.",
        r"(?:(?:5|five)[ -]?years? )?(?:integrated|int\.?|interrated)[ -]*m\.? ?sc\b\.?|\bi\.?m\.?sc\b",
    ),
    "MTECH": ("M.Tech", r"m\.? ?tech\b\.?"),
    "MSC": ("M.Sc.", r"m\.? ?sc\b\.?"),
    "BSC": ("B.Sc. (Hons)", r"b\.? ?sc\b\.?"),
    "PGD": ("Postgraduate Diploma in", r"(?:(?:post[ -]?graduate|pg) diploma|pgd)\b"),
    "MINOR": ("Minor in", r"minors?\b(?: (?:degree|programme|program))?"),
    "MA": ("MA", r"m\.?a\b\.?"),
    "BA": ("BA", r"b\.?a\b\.?"),
}
_ALONE = {"MSW": "Master of Social Work (MSW)", "BSW": "Bachelor of Social Work (BSW)"}
_BTECH = r"\bb\.? ?tech\b\.?"
_ANY_DEGREE = re.compile(rf"\b(?:{'|'.join(pattern for _, pattern in DEGREES.values())})|{_BTECH}", re.IGNORECASE)
_TYPOS = {"engeering": "engineering", "maths": "mathematics", "math": "mathematics", "comm": "communication"}
_TYPOS |= dict.fromkeys(("honors", "hon", "hons"), "")
_CAPITALS = {"vlsi", "bmm", "dda", "iot"} | {code.lower() for code in ALIASES if code != "ARE"}
_SMALL = {"and", "of", "in", "with", "for", "the"}


def proper_name(code: str, titles: Iterable[str]) -> str:
    """ "M.TECH - VLSI DESIGN-2018" as "M.Tech VLSI Design". Titles of files are cut or mistyped now and then, so
    the title of another year completes them."""
    head, _, rest = code.partition("-")
    if code in _ALONE:
        return _ALONE[code]
    parts = [part.lower() for part in rest.split("-") if part] if head in DEGREES else []
    known = []
    for title in titles:
        plain = re.sub(
            r"\(\s*hon\w*\.?\s*\)|\bhono\w+ with research in\b|\b(?:19|20)\d\d\b.*", " ", title, flags=re.IGNORECASE
        )
        words = re.findall(r"[A-Za-z]+|[()&]", _ANY_DEGREE.sub(" ", plain))
        words = [_TYPOS.get(word.lower(), word) for word in words]
        words = [word for word in words if word]
        words = words[1:] if words and words[0].lower() == "in" else words
        held = sum(any(word.lower().startswith(part) for word in words) for part in parts)
        known.append((held, -len(words), " ".join(words)))
    name = max(known)[2] if known else ""
    if code in ALIASES and (name.upper() == code or _words(name) <= _words(ALIASES[code])):
        name = ALIASES[code]
    name = " ".join(
        word.upper() if word.lower() in _CAPITALS else word.lower() if word.lower() in _SMALL else word.capitalize()
        for word in name.replace("&", "and").replace("(", "( ").split()
    )
    name = re.sub(r"\( ", "(", name)
    name = re.sub(r"\((\w)", lambda found: found[0].upper(), re.sub(r"\s+\)", ")", name))
    return f"{DEGREES[head][0] if head in DEGREES else 'B.Tech'} {name}".strip() or code


def called(code: str, titles: dict[str, dict[str, str]]) -> str:
    """How answers call a programme: "CSE", but "M.Tech VLSI Design", whose code nobody knows."""
    return max(titles[code].values()) if "-" in code and code in titles else code


_MEANS = {
    "ai": ("artificial", "intelligence"),
    "ml": ("machine", "learning"),
    "aiml": ("artificial", "intelligence", "machine", "learning"),
    "ds": ("data", "science"),
    "cs": ("computer", "science"),
    "cse": ("computer", "science"),
    "iot": ("internet", "things"),
    "maths": ("mathematics",),
    "math": ("mathematics",),
    "mech": ("mechanical",),
    "psych": ("psychology",),
    "journalism": ("journalism",),
}
_NO_NAME = _SMALL | {"engineering", "engg", "hons", "hon", "honours", "honors", "research", "specialization", "a"}


def _canonical(word: str) -> tuple[str, ...]:
    """The words that a word stands for, without their plural: "ai" and "networks"."""
    return tuple(
        re.sub(r"ies$", "y", one) if one.endswith("ies") else one.rstrip("s") for one in _MEANS.get(word, (word,))
    )


def _named_words(name: str) -> frozenset[str]:
    found = re.findall(r"[a-z]+", _ANY_DEGREE.sub(" ", name.lower()))
    return frozenset(one for word in found if word not in _NO_NAME for one in _canonical(word))


# B.Tech programmes in words. The first group is a programme wherever a semester, a year or "subjects" is named; the
# second is also the name of a course or a field, so it takes "B.Tech", a semester or a year.
_IN_WORDS = (
    ("AID", r"(?:artificial intelligence|ai) (?:and|&) (?:data science|ds)", False),
    ("ECE", r"electronics (?:and|&) communications?", True),
    ("EEE", r"electrical (?:and|&) electronics", True),
    ("ELC", r"electrical (?:and|&) computer", True),
    ("EAC", r"electronics (?:and|&) computer", True),
    ("CCE", r"computer (?:and|&) communications?", True),
    ("ARE", r"(?:automation (?:and|&) robotics|robotics (?:and|&) automation)", True),
    ("CSE", r"computer science", True),
    ("MEE", r"mechanical", True),
    ("AEE", r"aerospace", True),
    ("CHE", r"chemical", True),
    ("CIE", r"civil", True),
    ("CYS", r"cyber ?security", False),
    ("AIE", r"artificial intelligence|ai", False),
    ("EEE", r"electrical", True),
    ("ECE", r"electronics", True),
)
_TERM = r"(?:first|second|third|fourth|final|[1-4](?:st|nd|rd|th)) (?:year|sem)"
_ENDS = (
    r"(?: (?:and|&))?(?: (?:engineering|engg|eng))?(?= *(?:$|[|?.,]|(?:19|20)\d\d\b|sem(?:ester)?s?\b|s[1-8]\b"
    r"|branch\b|dep\w*\b|students?\b|program(?:me)?\b|curriculum\b|electives?\b|subjects?\b|courses?\b|credits?\b"
    rf"|regulation\b|batch\b|b\.? ?tech\b|syllabus\b|labs?\b|has\b|have\b|{_TERM}))"
)
_OF_A_PROGRAMME = re.compile(
    r"\b(?:sem(?:ester)?s?|s[1-8]|subjects?|courses?|curriculum|electives?|credits?|labs?|branch|department|dept"
    r"|program(?:me)?|(?:19|20)\d\d|students?|years?|nptel)\b"
)
_OF_A_TERM = re.compile(
    r"\b(?:sem(?:ester)?s?|s[1-8]|(?:19|20)\d\d|(?:first|second|third|fourth|final|[1-4](?:st|nd|rd|th)) year)\b"
)


_WORDY = re.compile("|".join(name for _, name, _ in _IN_WORDS))


def in_words(text: str) -> bool:
    """Whether a message may name a programme in words, so that it is worth looking up their names."""
    return _ANY_DEGREE.search(text) is not None or _WORDY.search(text) is not None


def with_codes(text: str, titles: dict[str, dict[str, str]]) -> str:
    """Writes the programme that a message names in words as its code, which the readers of messages know:
    "btech aerospace 2023" as "aee 2023" and "mtech vlsi design" as "mtech-vlsi-design"."""
    for degree, (_, pattern) in DEGREES.items():
        if found := re.search(rf"\b(?:{pattern})", text):
            return _of_a_degree(text, found, degree, titles)
    has_degree = re.search(_BTECH, text) is not None
    if not has_degree and not _OF_A_PROGRAMME.search(text):
        return text
    for code, name, plain in _IN_WORDS:
        if code in titles and (has_degree or plain or _OF_A_TERM.search(text)):
            # "Are" alone is a word.
            short = "btech-are" if code == "ARE" else code.lower()
            shorter = re.sub(rf"(?:{_BTECH} (?:in )?)?\b(?:{name})\b{_ENDS}", short, text, count=1)
            if shorter != text:
                return shorter
    return text


def _of_a_degree(text: str, found: re.Match[str], degree: str, titles: dict[str, dict[str, str]]) -> str:
    names = {
        code: _named_words(max(years.items())[1]) for code, years in titles.items() if code.startswith(f"{degree}-")
    }
    known = set().union(*names.values()) if names else set()

    def run(words: list[str]) -> list[str]:
        """The words from here on that name a programme of this degree."""
        kept: list[str] = []
        for word in words:
            plain = word.strip("().,&-")
            if plain and plain not in _NO_NAME and not set(_canonical(plain)) <= known:
                break
            kept.append(word)
        while kept and kept[-1].strip("().,&-") in _SMALL | {""}:
            kept.pop()
        return kept

    after = text[found.end() :].split()
    before = text[: found.start()].split()
    named, behind = run(after), True
    if not _named_words(" ".join(named)):
        named, behind = run(before[::-1])[::-1], False
    wanted = _named_words(" ".join(named))
    fitting = {code: len(words - wanted) for code, words in names.items() if wanted and wanted <= words}
    closest = [code for code, extra in fitting.items() if extra == min(fitting.values())]
    if not closest or len({names[code] for code in closest}) > 1:
        return text
    # One programme can have two codes, each with regulations of its own.
    year = re.search(r"\b(?:19|20)\d\d\b", text)
    code = max(closest, key=lambda one: (year is not None and year[0] in titles[one], max(titles[one])))
    rest = (
        [*before, code.lower(), *after[len(named) :]]
        if behind
        else [*before[: len(before) - len(named)], code.lower(), *after]
    )
    return " ".join(rest)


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
    if "-" in plain and plain in known:
        return plain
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
