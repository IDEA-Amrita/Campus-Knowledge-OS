"""Read the shorthand students type: "cseb", "4th sem", "daa"."""
from collections import Counter
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.access import course_scope

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
_NUMBER = r"(\d{1,2}|viii|vii|vi|iv|ix|iii|ii|i|v|x)"
_SEMESTER = re.compile(rf"\bsem(?:ester|s)?\s*[-:.]?\s*{_NUMBER}\b|\b{_NUMBER}\s*(?:st|nd|rd|th)?\s*[- ]?sem(?:ester|s)?\b|\bs([1-9]|10)\b", re.I)
_YEAR = re.compile(r"\b(?:([1-5])\s*(?:st|nd|rd|th)|(first|second|third|fourth|final|fifth))\s*(?:-\s*)?(?:yr|year)s?\b", re.I)
_YEARS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "final": 4, "fifth": 5}
_JOINING = {"and", "of", "the", "for", "in", "to", "with", "on", "a", "an"}
# Course initials are only looked for in questions about courses, so "id card" stays an ID card.
_COURSE_CUE = re.compile(r"\b(credits?|syllabus|pre-?req\w*|units?|topics?|exams?|mid ?-?(?:term|sem)s?|end ?-?sems?|l-?t-?p|labs?|subjects?|"
                         r"courses?|papers?|pyqs?|marks|electives?|semester|sem)\b", re.I)
_NOT_COURSES = {
    "a", "am", "an", "and", "any", "are", "as", "at", "be", "by", "can", "ce", "date", "dates", "day", "did", "do", "does", "eg", "end", "etc",
    "exam", "exams", "for", "from", "get", "give", "has", "have", "hi", "hod", "how", "hrs", "id", "if", "in", "is", "it", "its", "lab", "labs",
    "last", "list", "ltp", "ltpc", "many", "mark", "marks", "max", "me", "mid", "min", "my", "need", "new", "next", "no", "not", "of", "off", "old",
    "on", "one", "open", "or", "our", "out", "pe", "pg", "phd", "plan", "pm", "pyq", "re", "sec", "sem", "sems", "show", "slot", "so", "tell",
    "term", "test", "the", "this", "time", "to", "topic", "two", "type", "ug", "unit", "units", "up", "us", "vs", "was", "we", "what", "when",
    "which", "who", "why", "will", "with", "year", "yr", "you", "btech", "mtech", "bsc", "msc", "imsc", "mba", "bca", "mca", "ba", "ma", "cgpa", "sgpa",
}
PROGRAMME_NAMES = {"CSE": "computer science", "ECE": "electronics and communication", "EEE": "electrical and electronics", "MEE": "mechanical|mech",
                            "CIV": "civil", "CIE": "civil", "CYS": "cyber ?security", "CHE": "chemical", "AEE": "aerospace|aero", "ARE": "automation and robotics|robotics", "DAS": "data science",
                            "CCE": "computer and communication", "ELC": "electrical and computer", "PHY": "physics", "FSN": "food science"}
# Codes that are ordinary words count only when typed in capitals.
WORD_LIKE_CODES = {"ARE", "AIM", "AID", "AT", "ED"}


def semester_of(query: str) -> int | None:
    match = _SEMESTER.search(query)
    if match is None:
        return None
    value = next(filter(None, match.groups())).lower()
    return _ROMAN.get(value) or int(value)


def year_of(query: str) -> int | None:
    match = _YEAR.search(query)
    return (int(match[1]) if match[1] else _YEARS[match[2].lower()]) if match else None


def with_plain_semester(query: str) -> str:
    """Write "4th sem", "IV sem" and "s4" as "semester 4"."""
    semester = semester_of(query)
    return _SEMESTER.sub(f" semester {semester} ", query, count=1).strip() if semester else query


def mentions(code: str, query: str) -> bool:
    """Whether a programme code is named, in any case unless it is also a word."""
    return re.search(rf"\b{re.escape(code)}\b", query, 0 if code in WORD_LIKE_CODES else re.I) is not None


def initials(name: str) -> set[str]:
    """Short forms of a name, with and without its joining words: "daa" for Design and Analysis of Algorithms."""
    words = [word.lower() for word in re.findall(r"[A-Za-z]+", re.sub(r"\([^)]*\)", " ", re.sub("database", "data base", name, flags=re.I)))]
    main = [word for word in words if word not in _JOINING]
    return {"".join(word[0] for word in part) for part in (words, main) if len(main) >= 2}


def possible_initials(query: str) -> list[str]:
    return [word for word in dict.fromkeys(re.findall(r"\b[a-z]{2,5}\b", query.lower())) if word not in _NOT_COURSES]


async def with_course_names(session: AsyncSession, user: dict, query: str) -> str:
    """Replace course initials with the full name used in the curricula the reader may see."""
    wanted = possible_initials(query) if _COURSE_CUE.search(query) else []
    if not wanted:
        return query
    where, params = course_scope(user)
    rows: list[Any] = (await session.execute(text(
        "SELECT c.course_name,c.department_code,c.regulation_year FROM curriculum_courses c JOIN documents d ON d.id=c.document_id WHERE "
        + " AND ".join(where)), params)).all()
    departments = {row[1] for row in rows if row[1]}
    named = [row for row in rows if row[1] and mentions(row[1], query)]
    for word in wanted:
        if word.upper() in departments:
            continue
        for group in (named, rows):
            names = Counter(row[0] for row in group if word in initials(row[0]))
            if names:
                query = re.sub(rf"\b{word}\b", names.most_common(1)[0][0].replace("\\", ""), query, count=1, flags=re.I)
                break
    return query
