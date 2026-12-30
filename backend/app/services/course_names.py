"""Finds the name of a course in a sentence: "os", "compiler" and "design and analysis of algorithms"."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import cast

from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CurriculumCourse, Document
from app.schemas.auth import CurrentUser
from app.services.programmes import ALIASES, initials
from app.services.rbac import reader_scope

CODE = re.compile(r"\b\d{2}\s?[a-z]{2,4}\s?\d{3}\b")
_JOINING = frozenset("a an and for in of on the to using with".split())
# One of these alone names no course.
_GENERIC = frozenset(
    """advanced analysis application applications applied art arts basic basics business campus communication computer
    computers computing concepts control data design development electrical elements engineering environment
    experience exploring foundation foundations fundamentals general health human india indian information insights
    introduction laboratory language languages learning lessons life management materials message methods mining modern
    object personal phase power practice practices principles process processes production programming project projects
    quality research science sciences scientific service services skills social society structures studies study system
    systems technical technique techniques technologies technology theory thinking thought topics traditional web
    world year video mobile graphics features free open professional elective electives seminar internship thesis
    dissertation class exam exams student students school department branch credit credits syllabus question questions
    paper papers semester""".split()
)
_EVERYDAY = frozenset(
    """about after again all also am an and any are as ask at be been best bet but by call can cir day days did do does
    easy end even ever few find for from full get give go good got had hard has have he hello help her here hi him his
    hours how i if in into is it its just know last let like list long make man many may me mid more most much my name
    need new next no not now of off ok on once one only or our out over own part pass plan pls put same sat say see
    sem send she show six so some such sun tell ten term test than that the them then there they this time to today
    too top two up us use used very via want was way we wed week well were what when where which who why will with
    yes yet you your""".split()
)
# What students call a course that is printed under another name.
_KNOWN_AS = {
    "functional programming": "functional languages",
    "functional language": "functional languages",
    "oops": "object oriented programming",
    "oops concepts": "object oriented programming",
    "cir": "life skills for engineers",
    "soft skills": "life skills for engineers",
    "life skill": "life skills for engineers",
    "lse": "life skills for engineers",
    "evs": "environmental science",
    "environmental studies": "environmental science",
    "ai": "artificial intelligence",
    "automata": "theory of computation",
    "automata theory": "theory of computation",
    "computer architecture": "computer organization and architecture",
    "live in lab": "live in labs",
    "constitution": "indian constitution",
}


@dataclass(frozen=True)
class Course:
    code: str
    name: str
    semester: int | None
    elective: bool
    programme: str
    regulation: str

    @cached_property
    def plain(self) -> str:
        return _plain(self.name)

    @cached_property
    def words(self) -> frozenset[str]:
        found = [word for word in self.plain.split() if word not in _JOINING]
        return frozenset([*found, *(_stem(word) for word in found)])

    @cached_property
    def short(self) -> frozenset[str]:
        return frozenset(initials(self.name))


_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}


def _plain(text: str) -> str:
    """ "Project Phase - II" is "project phase 2"."""
    words = re.findall(r"[a-z0-9+]+", text.lower().replace("\u2019", "").replace("&", " and "))
    return " ".join(_ROMAN.get(word, word) if place else word for place, word in enumerate(words))


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word


async def courses_of(db: AsyncSession, user: CurrentUser, programme: str | None) -> list[Course]:
    """The courses of one programme, or of all of them, as far as the reader may see them."""
    if (known := db.info.get(("courses", user.id, programme))) is None:
        known = db.info["courses", user.id, programme] = await _courses_of(db, user, programme)
    return cast(list[Course], known)


_AROUND_AND = re.compile(r"([\w'-]+) (?:and|&|of) (?=([\w'-]+))")


def around_and(name: str) -> list[tuple[str, str]]:
    return _AROUND_AND.findall(name.lower())


async def joined_words(db: AsyncSession, user: CurrentUser, message: str) -> set[tuple[str, str]]:
    """The words around the "and" and the "of" of course titles: "design" and "analysis". For the courses of another
    programme the whole title has to be in the message."""
    text = " ".join(message.lower().replace("&", " and ").split())
    if not re.search(r" (?:and|n|nd) |,", text):
        return set()
    known = await courses_of(db, user, user.department_code) if user.department_code else []
    own = {course.plain: course.name for course in known}
    plain = func.replace(func.lower(CurriculumCourse.course_name), "&", "and")
    others = await db.scalars(
        select(CurriculumCourse.course_name)
        .where(plain.like("% and %"), literal(text).like(func.concat("%", plain, "%")))
        .distinct()
        .limit(50)
    )
    # "Machine learning and artificial intelligence" is one course elsewhere, and two for those who have each of them.
    joined = [name for name in others if not all(part in own for part in _plain(name).split(" and ", 1))]
    return {pair for name in [*own.values(), *joined] for pair in around_and(name)}


async def _courses_of(db: AsyncSession, user: CurrentUser, programme: str | None) -> list[Course]:
    item = CurriculumCourse
    query = (
        select(
            item.course_code, item.course_name, item.semester, item.course_type, item.elective_group_id,
            item.department_code, item.regulation_year,
        )
        .join(Document, Document.id == item.document_id)
        .where(reader_scope(user))
    )  # fmt: skip
    if programme:
        query = query.where(item.department_code == programme)
    return [
        Course(code, name, semester, kind != "core" or bool(group), department, regulation)
        for code, name, semester, kind, group, department, regulation in await db.execute(query)
    ]


def _named(phrase: str, known: Sequence[Course]) -> tuple[int, list[Course]]:
    """The courses that a phrase can mean, with nothing else in it, and how sure that is, from 0 to 3."""
    plain = _plain(phrase)
    if CODE.fullmatch(plain):
        code = plain.replace(" ", "").upper()
        return 3, [course for course in known if course.code.replace(" ", "") == code]
    plain = _KNOWN_AS.get(plain, plain)
    if exact := [course for course in known if course.plain == plain]:
        return 3, exact
    if " " not in plain and 2 <= len(plain) <= 6 and plain not in _EVERYDAY and plain.upper() not in ALIASES:
        if short := [course for course in known if plain in course.short]:
            return 2, short
    words = [word for word in plain.split() if word not in _JOINING]
    if not words or (len(words) == 1 and (len(words[0]) < 5 or words[0] in _GENERIC or words[0] in _EVERYDAY)):
        return 0, []
    if set(words) <= _GENERIC and len(words) < 3:
        # "Data mining" and "power systems" are names all the same, when a title begins or ends with them.
        ends = re.compile(rf"^{re.escape(plain)}\b|\b{re.escape(plain)}$")
        return 1, [course for course in known if ends.search(course.plain)]
    sure = 2 if len(words) > 1 or phrase != plain else 1
    return sure, [course for course in known if all(_stem(word) in course.words for word in words)]


def meant(found: Sequence[Course], regulation: str | None, semester: int | None) -> list[Course]:
    """The most likely one: of the reader's regulation, then of this semester, then a core course. Several that are as
    likely as each other are all returned, one for each name."""

    def rank(course: Course) -> tuple[bool, bool, bool, int]:
        # A course for other branches has the same name as the one the reader takes.
        other = semester is not None and course.semester != semester
        return course.regulation != regulation, other, course.elective, course.semester or 99

    newest = max((course.regulation for course in found), default="")
    if regulation not in {course.regulation for course in found}:
        regulation = newest
    best = min(map(rank, found), default=None)
    names = {course.plain: course for course in reversed(found) if rank(course) == best}
    return list(names.values())


@dataclass(frozen=True)
class Match:
    """The courses that some words of a text can mean, those words, and the text with "@" in their place."""

    courses: list[Course]
    phrase: str
    text: str
    # From 0 to 3: "dynamic" is one word of many names, "daa" are initials and "operating systems" is a whole name.
    sure: int = 0


def find(text: str, known: Sequence[Course], filler: Callable[[str], bool], longest: int = 9) -> Match:
    """A full name counts more than initials, and those more than one word of a name. In "dp questions from daa" the
    course is the one after "from"."""
    words = text.split()
    best: tuple[tuple[int, bool, int], int, list[Course]] | None = None
    for length in range(min(longest, len(words)), 0, -1):
        for start in range(len(words) - length + 1):
            part = words[start : start + length]
            if "|" in part or "@" in part or filler(part[0]) or filler(part[-1]):
                continue
            sure, found = _named(" ".join(part), known)
            if not found:
                continue
            after = start > 0 and words[start - 1] in ("of", "in", "from", "for")
            rank = (sure, after, length)
            if best is None or rank > best[0]:
                best = rank, start, found
    if best is None:
        return Match([], "", text)
    (sure, _, length), start, found = best
    phrase, rest = " ".join(words[start : start + length]), [*words[:start], "@", *words[start + length :]]
    return Match(found, phrase, " ".join(rest), sure)
