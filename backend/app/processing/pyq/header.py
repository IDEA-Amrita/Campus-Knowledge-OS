"""What a question paper says about itself. Values that are not printed stay empty instead of being guessed."""

import re
from typing import Any

from app.services.programmes import ALIASES

_CODE = re.compile(r"\b(\d{2}[A-Z]{2,4})[ -]?(\d{3}[A-Z]?)\b")
# "23Hindi 230" is the course 23HIN230, and nothing else on the paper names it.
_LANGUAGE = re.compile(r"\b(\d{2})\s?(HINDI|MALAYALAM|TAMIL|SANSKRIT|HIN|MAL|TAM|SAN)\s?(\d{3})\b", re.IGNORECASE)
_LANGUAGES = {"HIN": "Hindi", "MAL": "Malayalam", "TAM": "Tamil", "SAN": "Sanskrit"}
# Papers from before 2015 have codes without a year, such as CSE201.
_OLD_CODE = re.compile(
    r"\b(?!(?:PART|MAX|TIME|PAGE|ROLL|JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC|YEAR|SEM)\b)"
    r"([A-Z]{2,4})\s?-?(\d{3})(?!\d)"
)
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?"
    r"|nov(?:ember)?|dec(?:ember)?)"
)
_DATED = re.compile(rf"(?<![a-z]){_MONTH}\W{{0,3}}(?:\d{{1,2}}\W{{1,3}})?((?:19[89]|20[0-4])\d)(?!\d)", re.IGNORECASE)
_YEAR_FIRST = re.compile(rf"(?<!\d)((?:19[89]|20[0-4])\d)\W?{_MONTH}(?![a-z])", re.IGNORECASE)
_YEAR = re.compile(r"(?<!\d)((?:19[89]|20[0-4])\d)(?!\d)")
_EXAMS = (
    (
        "lab_evaluation",
        re.compile(
            r"\blab(?:oratory)?\s+(?:eval(?:uation)?|exam(?:ination)?|test)\b|\blab\b[\s\-\u2013]+question paper"
            r"|\bevaluation\s*[-\u2013]?\s*\d\b",
            re.IGNORECASE,
        ),
    ),
    ("supplementary", re.compile(r"supplement|arrear|make\s?-?up|re-?exam", re.IGNORECASE)),
    ("model", re.compile(r"\bmodel\s+(?:question|exam|paper)", re.IGNORECASE)),
    (
        "mid_semester",
        re.compile(
            r"\bmid\b|mid[\s-]?(?:sem|term)|periodical|\b(?:first|second)\s+assessment|(?<![a-z\d])p[12](?![a-z\d])"
            r"|\b(?:test|assessment)\s*-?\s*(?:i{1,2}|[12])\b",
            re.IGNORECASE,
        ),
    ),
    (
        "end_semester",
        re.compile(r"end[\s-]?sem|\bdegree examinations?\b|\bfinal exam|\bregular\b|\bsemester examinations?\b", re.I),
    ),
)
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_ROMANS = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
_SEMESTER = re.compile(
    rf"\b(?:({'|'.join(_ORDINALS)}|\d{{1,2}}(?:st|nd|rd|th)|{'|'.join(reversed(_ROMANS))})\s+sem(?:ester)?\b"
    rf"|sem(?:ester)?\s*[-:]?\s*(\d{{1,2}}|{'|'.join(sorted(_ROMANS, key=len, reverse=True))})\b)",
    re.IGNORECASE,
)
_NOT_A_NAME = re.compile(
    r"\b(?:time|duration|max(?:imum)?|marks|hours?|hrs|roll|reg(?:ister)?|answer|examinations?|semester|degree|date"
    r"|amrita|vidyapeetham|university|department|branch|common|page|course code|course name|subject|part)\b",
    re.IGNORECASE,
)


def _semester(text: str) -> int | None:
    if not (found := _SEMESTER.search(text)):
        return None
    value = (found[1] or found[2]).lower()
    if value in _ORDINALS:
        return _ORDINALS.index(value) + 1
    number = _ROMANS.index(value) + 1 if value in _ROMANS else int(re.sub(r"\D", "", value))
    return number if 1 <= number <= 10 else None


def _year(text: str) -> int | None:
    for pattern in (_DATED, _YEAR_FIRST):
        if found := pattern.search(text):
            return int(found[1])
    years = set(_YEAR.findall(text))
    return int(years.pop()) if len(years) == 1 else None


def _exam(text: str) -> str | None:
    return next((name for name, pattern in _EXAMS if pattern.search(text)), None)


def readable(name: str) -> str:
    """ "LINEAR ALGEBRA" as a course name is usually written. A single word in capitals can be an abbreviation."""
    if not name.isupper() or " " not in name:
        return name
    return re.sub(r"(?<=\s)(And|Of|The|For|In|To|With)\b", lambda word: word[0].lower(), name.title())


def _name(text: str) -> str | None:
    text = re.split(r"\s{3,}|[\[(]|\b(?:time|max(?:imum)?|marks|duration)\b", text, maxsplit=1, flags=re.IGNORECASE)[0]
    text = " ".join(text.split()).strip(" :-\u2013\u2014.,|/")
    if not re.search(r"[A-Za-z]{3}", text) or _NOT_A_NAME.search(text):
        return None
    return readable(text)[:255]


_SPELLINGS = [
    (re.compile(pattern), usual)
    for pattern, usual in (
        (r"\belectronic engineering\b", "electronics engineering"),
        (r"\bcommunications engineering\b", "communication engineering"),
        (r"\bcomputer science engineering\b", "computer science and engineering"),
        (r"\bautomation and robotics\b(?! engineering)", "automation and robotics engineering"),
        # A branch of its own, whose papers are not those of CSE.
        (r"\bcomputer science and engineering\s*\W\s*(?=cyber security)", ""),
        (r"\bcomputer science and engineering\s*\W\s*artificial intelligence\b", "artificial intelligence engineering"),
    )
]


def _branches(text: str) -> list[str]:
    plain = " ".join(text.lower().replace("&", " and ").split())
    for spelling, usual in _SPELLINGS:
        plain = spelling.sub(usual, plain)
    found = {code for code, name in ALIASES.items() if re.search(rf"\b{name}\b", plain)}
    # "(Common to CSE, ECE and EEE)"
    for listed in re.findall(r"(?:common (?:to|for)|branch(?:es)?\s*[:\-])\s*([^)\n]{2,80})", text, re.IGNORECASE):
        found |= {code for code in ALIASES if re.search(rf"\b{code}\b", listed)}
    return sorted(found)


_AGAIN = re.compile(r"\b(?:amrita|at?m?.?ita|anuita)\s+vis\w+\s+vid", re.IGNORECASE)


def papers_in(pages: list[str]) -> int:
    """How many papers one file holds. Old papers are often bound together, and their years would be mixed up."""
    seen = set()
    for page in pages:
        top = page[:600]
        if _AGAIN.search(top) and (year := _year(top)):
            seen.add((year, _exam(top)))
    return len(seen)


def read_header(header: list[str], hints: str = "") -> dict[str, Any]:
    """The printed header comes first. The hints are the names of the file and its collection in the archive."""
    header = header[:30]
    printed, hints = "\n".join(header), re.sub(r"%20|_", " ", hints)
    code = name = None
    header = [_LANGUAGE.sub(lambda found: f"{found[1]}{found[2][:3].upper()}{found[3]}", line) for line in header]
    language = _LANGUAGE.search(f"{printed}\n{hints}")
    printed = "\n".join(header)
    hints = _LANGUAGE.sub(lambda found: f"{found[1]}{found[2][:3].upper()}{found[3]}", hints)
    for text in (printed, hints.upper()):
        if found := _CODE.search(text) or _OLD_CODE.search(text):
            code = "".join(found.groups())
            break
    if code:
        spaced = re.compile(rf"{code[:-3]}\s?-?{code[-3:]}" if code[-1].isdigit() else code)
        for number, line in enumerate(header):
            if found := spaced.search(line):
                around = [
                    line[found.end() :],
                    line[: found.start()],
                    *header[number + 1 : number + 2],
                    *header[number - 1 : number],
                ]
                name = next((value for text in around if (value := _name(text))), None)
                break
    if language and (name is None or name.lower().startswith("set ")):
        name = _LANGUAGES[language[2][:3].upper()]
    # "Introduction to Electrical and Electronics Engineering" is a course here, not a branch.
    branches = _branches(printed.replace(name, " ") if name else printed)
    return {
        "subject_code": code,
        "subject_name": name,
        "branch": ",".join(branches)[:50] or None,
        "academic_year": _year(printed) or _year(hints),
        "exam_type": _exam(printed) or _exam(hints),
        "semester": _semester(printed) or _semester(hints),
    }
