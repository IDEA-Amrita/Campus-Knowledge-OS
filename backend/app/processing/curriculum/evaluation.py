"""Reads how a course is marked from the lines that a curriculum prints below "Evaluation pattern"."""

import re
from dataclasses import dataclass, field

_RATIO = re.compile(r"(?<!\d)(\d{2,3})\s*[:/]\s*(\d{1,2})(?!\d)")
# "Periodical 1 (P1) 15": the first number belongs to the name.
_COUNTED = re.compile(
    r"\b(periodicals?|quiz|assignment|test|review|phase|mid[\s-]*term(?:\s+exam\w*)?|viva|paper|report|presentation"
    r"|seminar)[\s-]*([1-6]|i{1,3})\b(?!\s*%)",
    re.IGNORECASE,
)
# "*CA - Can be quizzes" explains a part and carries no marks.
_NOTE = re.compile(
    r"(?:^|(?<=\s))[^\w\s(]*\s*(?P<what>(?:end[\s-]*semester|final|ca[tl]?|continuous\s+assessments?|lab|internals?|[A-Z]{2,4})"
    r"(?:\s*\([^)]{1,12}\))?(?:\s+(?:exam\w*|theory|lab|assessments?))*)\s*(?:[\u2013\u2014:-]\s*)?"
    r"(?P<says>(?:can|may|will|should|includes?|consists?|comprises?)\b)",
    re.IGNORECASE,
)
_PART = re.compile(
    r"(?P<name>[A-Za-z][^\d]*?)[\s\u2013\u2014:=-]*(?P<marks>\d{1,3})(?:\s*%|\s*marks\b)?(?![\d.])", re.IGNORECASE
)
_OF_WHAT = r"(?:\W{0,4}(?P<of>theory|lab(?:oratory)?|project|practicals?|assignments?|lab assignments?)\b)?"
# The parts that nearly every course has, however the columns beside them ran together. The last one in a text is meant.
_USUAL = (
    (re.compile(r"periodicals?\s?\u00a7([a-f])", re.IGNORECASE), "Periodical exam"),
    (
        re.compile(r"mid[\s-]*(?:term|sem(?:ester)?)(?:\s+exam\w*)?(?:\s?\u00a7([a-f]))?", re.IGNORECASE),
        "Mid-term exam",
    ),
    (
        re.compile(rf"contin(?:uous|ues|ous)\s+(?:internal\s+)?(?:assessments?|evaluation){_OF_WHAT}", re.IGNORECASE),
        "Continuous assessment",
    ),
    (
        re.compile(
            r"term\s+project\s*/\s*end[\s-]*sem\w*(?:\s+exam\w*)?|end[\s-]*sem\w*(?:\s+exam\w*)?\s*/\s*(?:term\s+)?projects?",
            re.IGNORECASE,
        ),
        "End semester exam or term project",
    ),
    (re.compile(rf"end[\s-]*sem(?:ester)?(?:\s+exam\w*)?{_OF_WHAT}", re.IGNORECASE), "End semester exam"),
)
_HEAD = re.compile(
    r"^(?:(?:assessments?|components?|internal|external|end|semester|weightages?|marks|total|s\.?\s?no|type|of|na|and"
    r"|evaluation|pattern|minimum|number|suggested|methods?)\b[\s/():%.,-]*)+",
    re.IGNORECASE,
)


# "Continuous Assessment (CA) - Aptitude 10 25" gives marks inside the semester and in the exam at its end.
_BOTH = re.compile(
    r"^(?P<name>[A-Za-z*][^\d\n]*?)\s+(?P<inside>\d{1,3}|-|NA)\s+(?P<outside>\d{1,3}|-|NA)\s*$", re.MULTILINE
)
# The heading of the next list runs into the last note: "...and Reports. FREE ELECTIVES OFFERED UNDER".
_NEXT_HEADING = re.compile(r"(?<=[a-z.])\s+(?:[A-Z][A-Z/ ]{4,}|(?:Professional |Open |Free )?Electives in [A-Z].*)$")


@dataclass
class Marking:
    """The parts of 100 marks, each with its marks inside the semester and in the end semester exam."""

    parts: list[tuple[str, int, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def outside(self) -> int:
        return sum(outside for _, _, outside in self.parts)


def _in_two_columns(text: str) -> Marking | None:
    marking = Marking()
    for found in _BOTH.finditer(text):
        if re.match(r"\W*total\b", found["name"], re.IGNORECASE):
            continue
        inside, outside = (int(value) if value.isdigit() else 0 for value in (found["inside"], found["outside"]))
        name = " ".join(re.sub(r"[*\u2022]|\((?:CA|CAT|CAL|P\s?\d)\)", " ", found["name"]).split())
        name = re.sub(r"^continuous\s?assessment\W+(?=\w)", "", name, flags=re.IGNORECASE).strip(" -\u2013")
        marking.parts.append((_name(name) or name[:1].upper() + name[1:], inside, outside))
    if len(marking.parts) < 2 or sum(inside + outside for _, inside, outside in marking.parts) != 100:
        return None
    first = _NOTE.search(" ".join(text.split()))
    marking.notes = _notes(" ".join(text.split())[first.start() :]) if first else []
    return marking


def read_marking(text: str) -> Marking | None:
    """None unless the parts add up to 100: anything else is better shown as it is printed."""
    return _in_one_column(text) or _in_two_columns(text)


def _in_one_column(text: str) -> Marking | None:
    plain = " ".join(text.replace("\u00a7", " ").split())
    ratio = _RATIO.search(plain[:14])
    if ratio:
        plain = plain.replace(ratio[0], " ", 1)
    first = _NOTE.search(plain)
    body, notes = (plain[: first.start()], plain[first.start() :]) if first else (plain, "")
    # The hours and the full marks of the exam stand in brackets.
    detail = re.search(r"\(\s*(\d{2,3})\s*marks?\s*[;,\u2013-]*\s*(?:(\d)\s*hours?)?[^)]*\)", body, re.IGNORECASE)
    body = re.sub(r"\([^()]*\d[^()]*\)", " ", body)
    body = _COUNTED.sub(lambda found: f"{found[1]}\u00a7{'abcdef'[_number(found[2]) - 1]}", body)
    marking = Marking()
    for found in _PART.finditer(body):
        name = _name(found["name"])
        if name is None:
            return None
        if name:
            marks, last = int(found["marks"]), name.startswith("End semester")
            marking.parts.append((name, 0 if last else marks, marks if last else 0))
    if sum(inside + outside for _, inside, outside in marking.parts) != 100 or len(marking.parts) < 2:
        return None
    if len({name for name, _, _ in marking.parts}) < len(marking.parts):
        return None
    if not marking.outside or (ratio and int(ratio[1]) + int(ratio[2]) == 100 and int(ratio[2]) != marking.outside):
        return None
    if detail:
        exam = f"{detail[1]} marks" + (f" in {detail[2]} hours" if detail[2] else "")
        marking.parts = [
            (f"{name} ({exam})" if outside else name, inside, outside) for name, inside, outside in marking.parts
        ]
    marking.notes = _notes(notes)
    return marking


def _number(text: str) -> int:
    return int(text) if text.isdigit() else len(text)


def _name(text: str) -> str | None:
    """A part as a reader would write it, empty for a total, and None when the text can't be told apart."""
    text = " ".join(re.sub(r"[*\u2022\uf0b7]+", " ", text).split())
    usual = [(found.end(), found, name) for pattern, name in _USUAL for found in pattern.finditer(text)]
    if usual:
        _, found, name = max(usual, key=lambda one: (one[0], len(one[1][0])))
        after = re.sub(r"\([A-Z\d ]{1,5}\)|\bNA\b|\b(?:[Ii]n|[Ee]x)ternal\b", " ", text[found.end() :])
        if re.search(r"\w", after):
            return None
        kinds = found.groupdict()
        if kinds.get("of"):
            return f"{name}, {kinds['of'].lower().replace('laboratory', 'lab')}"
        order = next((letter for letter in found.groups() if letter and len(letter) == 1), None)
        return f"{name} {'abcdef'.index(order) + 1}" if order else name
    if re.search(r"\btotal\b", text, re.IGNORECASE):
        return ""
    text = _HEAD.sub("", re.sub(r"\u00a7([a-f])", lambda found: f" {'abcdef'.index(found[1]) + 1}", text))
    text = re.sub(r"\s+(?:internal|external)$", "", text, flags=re.IGNORECASE).strip(" -\u2013:,()")
    return text[:1].upper() + text[1:] if 3 <= len(text) <= 60 and text.count("(") == text.count(")") else None


def _notes(text: str) -> list[str]:
    starts = [found.start() for found in _NOTE.finditer(text)]
    parts = [text[start:end] for start, end in zip(starts, [*starts[1:], len(text)], strict=False)]
    cleaned = (_NEXT_HEADING.sub("", part.strip(" *\u2022\uf0b7")) for part in parts)
    return [part for part in cleaned if len(part) > 12]
