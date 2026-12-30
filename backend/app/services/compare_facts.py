"""Semesters, programmes, courses, dates, topics and places side by side, from the records.

Every word has to be recognised. A question that wants an opinion gets the printed facts, and is told that nobody rated
the courses.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CurriculumCourse, Document
from app.processing.campus.calendar import say_date
from app.schemas.auth import CurrentUser
from app.services import (
    calendar_reader,
    calendar_service,
    class_service,
    course_names,
    event_service,
    lookup_service,
    paper_facts,
    place_service,
    pyq_service,
)
from app.services.calendar_days import GROUPS, group_of
from app.services.lookup_service import Found, evidence_from, grand_total, listed, semesters_of
from app.services.programmes import called, match_programme
from app.services.question_parts import AND, kept, loose
from app.services.quick_plan import CODES, NAMES
from app.services.rbac import reader_scope
from app.services.search_service import Evidence
from app.services.timetable_service import table

_MORE = re.compile(
    r"\b(?:more|most|max(?:imum)?|highest|higher|greater|larger|largest|bigger|biggest|heav(?:y|ier|iest))\b"
)
_LESS = re.compile(r"\b(?:less|lesser|least|fewer|fewest|min(?:imum)?|lowest|lower|smaller|smallest|light(?:er|est))\b")
_COMPARES = re.compile(
    r"\b(?:compar\w*|differ\w*|vs|versus|than|same|equal|between|better|best|or|side by side|both|among"
    r"|(?:which|what|who)(?: one)? of)\b"
)
_JUDGED = re.compile(
    r"\b(?:hard(?:er|est)?|tough(?:er|est)?|eas(?:y|ier|iest)|difficult|difficulty|better|best|scor(?:e|ing)"
    r"|useful|interesting|important|worth|choose|pick|prefer|recommend\w*|suggest|good)\b"
)
# Nothing in the records says how many students of a branch were placed.
_PROSPECTS = re.compile(
    r"\b(?:scope|futures?|placements?|placed|jobs?|salar(?:y|ies)|packages?|careers?|opportunit(?:y|ies)|demand|value)\b"
)
# What two programmes have in common, and not the same number of credits.
_SHARED = re.compile(
    r"\b(?:common(?:ly)?|shared?|overlap(?:s|ping)?|similar|alike|same (?:courses?|subjects?|papers?|syllabus)"
    r"|(?:courses?|subjects?|papers?)\b.*\b(?:same|both))\b"
)
_WORDS = set(
    """compare compared comparing comparison difference differences different differ between and or vs versus than
    which what is are was the a an of for in on to do does did has have having how many much more most maximum max
    highest higher greater larger largest bigger biggest heavy heavier heaviest less lesser least fewer fewest
    minimum min lowest lower smaller smallest light lighter lightest same equal both side by one ones give show
    tell me list get find please credit credits credited course courses subject subjects semester semesters sem
    sems programme programmes program programs branch branches department departments degree btech b.tech total
    number curriculum curricula regulation regulations batch scheme all each every with there i we my our who that
    it as if whether engineering complete whole overall load details detail about students year years structure
    """.split()
)


def _left(text: str, known: set[str] = _WORDS) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9+#][a-z0-9+#'.]*", text) if word.strip(".") not in known]


def _mark(evidence: list[Evidence], source: Evidence) -> str:
    """Adds a source once, and gives its number."""
    for number, one in enumerate(evidence, 1):
        if (one.document_id, one.page, one.section) == (source.document_id, source.page, source.section):
            if source.content not in one.content:
                one.content += f"\n{source.content}"
            return f"[{number}]"
    evidence.append(source)
    return f"[{len(evidence)}]"


# ---------------------------------------------------------------------------------------------------------------------
# Curricula


@dataclass
class Printed:
    """What one curriculum prints about its semesters."""

    code: str
    title: str
    regulation: str
    document: Document
    courses: list[CurriculumCourse]
    grand: tuple[int, re.Match[str]] | None
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"{self.title} {self.regulation}"

    def semesters(self) -> dict[int, int]:
        about = semesters_of(self.document)
        found = {int(number): one.get("total") or one.get("printed") for number, one in about.items()}
        # "20/22" leaves open which of the two it is.
        return {number: int(str(credits)) for number, credits in sorted(found.items()) if str(credits or "").isdigit()}

    @property
    def total(self) -> int | None:
        if self.grand:
            return int(self.grand[1][1])
        held = self.semesters()
        last = max((course.semester or 0 for course in self.courses), default=0)
        return sum(held.values()) if held and set(held) == set(range(1, last + 1)) else None

    def of(self, semester: int) -> list[tuple[str, str]]:
        """The courses of a semester with their credits, the places for electives included."""
        rows = [
            (course.course_name, f"{course.credits.normalize():f}" if course.credits is not None else "\u2013")
            for course in self.courses
            if course.semester == semester and course.course_type == "core"
        ]
        others = semesters_of(self.document).get(str(semester), {}).get("others", [])
        return rows + [(row["name"], str(row["credits"])) for row in others]

    def cite(self, evidence: list[Evidence], semester: int | None = None) -> str:
        """The page of a semester, or the one that prints the total."""
        if semester is None:
            if self.grand is None:
                return "".join(dict.fromkeys(self.cite(evidence, number) for number in self.semesters()))
            line = self.grand[1][0].strip()
            return _mark(evidence, evidence_from(self.document, self.grand[0], "Total credits", line))
        page = semesters_of(self.document).get(str(semester), {}).get("page", 1)
        lines = [f"{self.name}, semester {semester}: {self.semesters().get(semester, 'no total of')} credits"]
        lines += [f"{name}: {credits} credits" for name, credits in self.of(semester)]
        return _mark(evidence, evidence_from(self.document, page, "Semester table", "\n".join(lines)))


async def curriculum(
    db: AsyncSession, user: CurrentUser, programme: str, regulation: str | None, titles: dict[str, dict[str, str]]
) -> Printed | None:
    """The curriculum of a programme. Without a year, it is the one that the reader's batch follows."""
    years = sorted(titles.get(programme, {}), reverse=True)
    if not years or (regulation and regulation not in years):
        return None
    if regulation is None:
        limit = str(user.batch_year or 9999)
        own = user.regulation_year if user.regulation_year in years else None
        regulation = own or next((year for year in years if year <= limit), years[-1])
    rows = (
        await db.execute(
            select(CurriculumCourse, Document)
            .join(Document, Document.id == CurriculumCourse.document_id)
            .where(
                reader_scope(user),
                CurriculumCourse.department_code == programme,
                CurriculumCourse.regulation_year == regulation,
            )
            .order_by(CurriculumCourse.semester, CurriculumCourse.source_page, CurriculumCourse.course_code)
        )
    ).all()
    if not rows:
        return None
    document = rows[0][1]
    grand = await grand_total(db, document)
    return Printed(programme, called(programme, titles), regulation, document, [row[0] for row in rows], grand)


def semesters_in(text: str, own: int | None) -> tuple[list[int], str]:
    """The semesters that a message names, and the message without them."""
    found: list[int] = []
    for name, step in (("next", 1), ("last|previous", -1), ("this|current|my|our", 0)):
        pattern = rf"\b(?:{name}) sem(?:ester)?\b"
        if own and re.search(pattern, text) and 1 <= own + step <= 8:
            found.append(own + step)
            text = re.sub(pattern, " semester ", text)
    digits = re.compile(r"\b(?:s(?=\d\b))?([1-8])(?:st|nd|rd|th)?\b")
    found += [int(one[1]) for one in digits.finditer(text)]
    return list(dict.fromkeys(found)), digits.sub(" ", text)


async def _credits(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """Semesters, programmes and regulations by their credits: "which semester has more credits, 4 or 5"."""
    shared = _SHARED.search(text) is not None and not re.search(r"\bcredits?\b", text)
    if not (_COMPARES.search(text) or _MORE.search(text) or _LESS.search(text) or shared):
        return None
    if re.search(r"\b(?:electives?|exam\w*|class(?:es)?|time ?table|marks?|teachers?|faculty)\b", text):
        return None
    years = list(dict.fromkeys(re.findall(r"\b(20[12]\d)\b", text)))
    rest = re.sub(r"\b20[12]\d\b", " ", text)
    if not re.search(rf"\b(?:{CODES})\b", rest):
        rest = await lookup_service.with_programme_codes(db, user, rest)
    codes = list(dict.fromkeys(NAMES[one] for one in re.findall(rf"\b({CODES})\b(?!['.])", rest)))
    rest = re.sub(rf"\b(?:{CODES})\b", " ", rest)
    if len(codes) > 1 or len(years) > 1:
        # "Difference between ece and eee syllabus" means the whole curricula, "os syllabus" one course.
        rest = re.sub(r"\bsyllab(?:us|i)\b", " ", rest)
    prospects = _PROSPECTS.search(rest) is not None
    judged = len(codes) > 1 and (prospects or _JUDGED.search(rest) is not None)
    if judged:
        rest = _JUDGED.sub(" ", _PROSPECTS.sub(" ", rest))
    own = lookup_service.current_semester(user.batch_year, today) if user.batch_year else None
    semesters, rest = semesters_in(rest, own) if re.search(r"\bsem|\bs\d\b", rest) else ([], rest)
    if _left(rest, _WORDS | _SHARED_WORDS if shared else _WORDS):
        return None
    titles = await lookup_service.programme_titles(db, user)
    named = [match_programme(code, {code: "" for code in titles}) for code in codes]
    programmes = [code for code in named if code]
    if len(programmes) != len(codes):
        missing = codes[named.index(None)]
        return Found(missing=f"No curriculum for {missing} has been added", final=True) if len(codes) > 1 else None
    if len(programmes) > 1:
        plans = [await curriculum(db, user, code, years[0] if len(years) == 1 else None, titles) for code in programmes]
        held = [plan for plan in plans if plan]
        if len(held) != len(plans):
            return None
        if shared:
            return _in_common(held, semesters)
        if len(semesters) == 1:
            return _of_a_semester(held, semesters[0], text)
        found = _with_common(_whole_degrees(held, text), held, text)
        return _without_verdict(found, prospects) if judged else found
    programme = programmes[0] if programmes else match_programme(user.department_code, {code: "" for code in titles})
    if programme is None:
        return None
    if len(years) > 1:
        plans = [await curriculum(db, user, programme, year, titles) for year in years]
        held = [plan for plan in plans if plan]
        if len(held) != len(years):
            have = listed(sorted(titles.get(programme, {})))
            return Found(missing=f"I have the {have} curriculum of {called(programme, titles)} only", final=True)
        if shared:
            return _in_common(held, semesters)
        found = _of_a_semester(held, semesters[0], text) if len(semesters) == 1 else _whole_degrees(held, text)
        return _with_changes(found, held) if len(held) == 2 and not semesters else found
    every = re.search(r"\b(?:semesters|which sem(?:ester)?|each sem|every sem|sem(?:ester)? (?:has|with))\b", text)
    if len(semesters) < 2 and not (every and not semesters and re.search(r"\bcredits?\b|\bload\b|\bheav", text)):
        return None
    plan = await curriculum(db, user, programme, years[0] if years else None, titles)
    return _semesters_of_one(plan, semesters, text) if plan else None


def _without_verdict(found: Found | None, prospects: bool) -> Found | None:
    """ "Which branch is better, cse or ece" and "which has better placements"."""
    if found:
        figures = "I have no figures on placements or salaries, and nobody" if prospects else "Nobody"
        said = f"{figures} rates the branches in my records, so I can't say which one is better."
        found.direct = f"{said} What the curricula say: {found.direct}"
    return found


def _verdict(sizes: dict[str, int], text: str, what: str = "credits") -> str:
    """ "Semester 5 has more credits: 25 against 24 in semester 4"."""
    if len(sizes) > 2 and _LESS.search(text) and _MORE.search(text) and len(set(sizes.values())) > 1:
        # "Which semester has the most credits and which has the least".
        high, low = max(sizes.values()), min(sizes.values())
        tops, lows = ([name for name in sizes if sizes[name] == size] for size in (high, low))
        said = f"**{listed(tops)}** {'has' if len(tops) == 1 else 'have'} the most {what}: **{high}**."
        return f"{said} **{listed(lows)}** {'has' if len(lows) == 1 else 'have'} the fewest: **{low}**."
    least = _LESS.search(text) is not None and _MORE.search(text) is None
    order = sorted(sizes, key=lambda name: sizes[name], reverse=not least)
    first, others = order[0], order[1:]
    top = [name for name in order if sizes[name] == sizes[first]]
    if len(top) == len(order):
        return f"{listed(order)} have the same number of {what}: **{sizes[first]}**."
    if len(order) == 2:
        word = "fewer" if least else "more"
        return f"**{first}** has {word} {what}: **{sizes[first]}** against {sizes[others[0]]} in {others[0]}."
    word = "fewest" if least else "most"
    return f"**{listed(top)}** {'has' if len(top) == 1 else 'have'} the {word} {what}: **{sizes[first]}**."


def _yes_or_no(text: str, sizes: dict[str, int], names: Sequence[str]) -> str:
    """ "Does os have more credits than daa" wants to hear yes or no first."""
    if len(names) != 2 or not re.match(r"(?:is|are|does|do|has|have|did)\b", text):
        return ""
    first, second = sizes[names[0]], sizes[names[1]]
    if re.search(r"\b(?:same|equal)\b", text):
        return "Yes. " if first == second else "No. "
    if "than" not in text:
        return ""
    right = first < second if _LESS.search(text) else first > second
    return "Yes. " if right else "No. "


def _semesters_of_one(plan: Printed, asked: list[int], text: str) -> Found | None:
    held = plan.semesters()
    shown = [number for number in (asked or held) if number in held]
    if len(shown) < 2 or len(shown) < len(asked):
        return None
    evidence: list[Evidence] = []
    marks = {number: plan.cite(evidence, number) for number in shown}
    names = {number: f"Semester {number}" for number in shown}
    sizes = {names[number]: held[number] for number in shown}
    said = _yes_or_no(text, sizes, [names[number] for number in asked]) + _verdict(sizes, text)
    rows = [
        [str(number), f"{held[number]} {marks[number]}", str(len(plan.of(number)))]
        for number in (sorted(shown) if not asked else shown)
    ]
    lines = [f"{said} This is the {plan.name} curriculum.", "", *table(["Semester", "Credits", "Courses"], rows)]
    if len(shown) <= 3:
        for number in shown:
            courses = ", ".join(f"{name} ({credits})" for name, credits in plan.of(number))
            lines += ["", f"**Semester {number}**, with the credits: {courses}"]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


def _of_a_semester(plans: Sequence[Printed], semester: int, text: str) -> Found | None:
    """One semester of several programmes or regulations."""
    if any(semester not in plan.semesters() for plan in plans):
        return None
    evidence: list[Evidence] = []
    marks = {plan.name: plan.cite(evidence, semester) for plan in plans}
    sizes = {plan.name: plan.semesters()[semester] for plan in plans}
    said = _yes_or_no(text, sizes, [plan.name for plan in plans]) + _verdict(sizes, text)
    rows = [[p.name, f"{sizes[p.name]} {marks[p.name]}", str(len(p.of(semester)))] for p in plans]
    lines = [f"Semester {semester}: {said}", "", *table(["Programme", "Credits", "Courses"], rows)]
    for plan in plans:
        courses = ", ".join(f"{name} ({credits})" for name, credits in plan.of(semester))
        lines += ["", f"**{plan.name}**, with the credits: {courses}"]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


def _whole_degrees(plans: Sequence[Printed], text: str) -> Found | None:
    """The credits of whole programmes, with every semester."""
    evidence: list[Evidence] = []
    sizes = {plan.name: plan.total for plan in plans}
    known = {name: size for name, size in sizes.items() if size}
    if len(known) != len(plans):
        return None
    totals = {plan.name: plan.cite(evidence) for plan in plans}
    last = max(max(plan.semesters(), default=0) for plan in plans)
    rows = []
    for number in range(1, last + 1):
        cells = []
        for plan in plans:
            credits = plan.semesters().get(number)
            cells.append(f"{credits} {plan.cite(evidence, number)}" if credits else "\u2013")
        rows.append([str(number), *cells])
    rows.append(["**In all**", *(f"**{known[plan.name]}** {totals[plan.name]}" for plan in plans)])
    said = _yes_or_no(text, known, [plan.name for plan in plans]) + _verdict(known, text)
    lines = [f"{said} Credits by semester:", "", *table(["Semester", *(plan.name for plan in plans)], rows)]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


_SHARED_WORDS = set(
    "common commonly shared share overlap overlaps overlapping similar alike paper papers taught".split()
)
MOST_COURSES = 30


def _by_name(plan: Printed, semesters: Sequence[int] = ()) -> dict[str, CurriculumCourse]:
    """The core courses of a curriculum by their names in plain letters."""
    return {
        re.sub(r"[^a-z0-9]+", " ", course.course_name.lower().replace("&", "and")).strip(): course
        for course in plan.courses
        if course.semester and course.course_type == "core" and (not semesters or course.semester in semesters)
    }


def _in_common(plans: Sequence[Printed], semesters: Sequence[int]) -> Found | None:
    """The core courses that several programmes share, with the semester of each."""
    every = [_by_name(plan) for plan in plans]
    asked = [_by_name(plan, semesters) for plan in plans]
    if not all(asked):
        return None
    shared = [name for name in asked[0] if all(name in other for other in asked[1:])]
    evidence: list[Evidence] = []

    def cell(plan: Printed, course: CurriculumCourse) -> str:
        page = course.source_page or 1
        mark = _mark(evidence, evidence_from(plan.document, page, "Course list", lookup_service.course_line(course)))
        return f"{course.course_code}, semester {course.semester} {mark}"

    when = f" in semester {listed([str(one) for one in semesters], 'and')}" if semesters else ""
    who = listed([plan.name for plan in plans])
    lines = []
    if shared:
        rows = [
            [asked[0][name].course_name, *(cell(plan, held[name]) for plan, held in zip(plans, asked, strict=True))]
            for name in sorted(shared, key=lambda name: (asked[0][name].semester or 0, name))[:MOST_COURSES]
        ]
        count = f"{len(shared)} core course{'s' if len(shared) != 1 else ''}"
        lines = [f"{who} have **{count}** in common{when}:", ""]
        lines += table(["Course", *(plan.name for plan in plans)], rows)
        if len(shared) > MOST_COURSES:
            lines += ["", f"{len(shared) - MOST_COURSES} more are the same."]
    else:
        for plan in plans:
            for number in semesters or plan.semesters():
                plan.cite(evidence, number)
        marks = "".join(f"[{number}]" for number in range(1, len(evidence) + 1))
        lines = [f"{who} have no core course with the same name{when}. {marks}"]
    # "Common in semester 4" can miss a course that one of them has in another semester.
    apart = [name for name in every[0] if name not in shared and all(name in other for other in every[1:])]
    apart = [name for name in apart if any(name in held for held in asked)] if semesters else []
    if apart:
        rows = [
            [every[0][name].course_name, *(cell(plan, held[name]) for plan, held in zip(plans, every, strict=True))]
            for name in apart
        ]
        lines += ["", "Both have these too, in different semesters:", ""]
        lines += table(["Course", *(plan.name for plan in plans)], rows)
    lines += ["", "This compares the names of the core courses. Electives are chosen from lists of their own."]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


def _with_common(found: Found | None, plans: Sequence[Printed], text: str) -> Found | None:
    """ "Difference between cse and ece": besides the credits, what only one of them teaches."""
    if found is None or len(plans) != 2 or re.search(r"\bcredits?\b|\bsem\w*\b", text):
        return found
    first, second = (_by_name(plan) for plan in plans)
    shared = [first[name].course_name for name in first if name in second]
    found.direct = f"{found.direct}\n\n**Core courses of both** ({len(shared)}): {', '.join(shared) or 'none'}"
    for plan, own, other in ((plans[0], first, second), (plans[1], second, first)):
        names = [course.course_name for name, course in own.items() if name not in other]
        found.direct += f"\n\n**Only in {plan.name}** ({len(names)}): {', '.join(names)}"
    return found


def _with_changes(found: Found | None, plans: Sequence[Printed]) -> Found | None:
    """What a new regulation added and dropped."""
    if found is None or plans[0].code != plans[1].code:
        return found
    older, newer = sorted(plans, key=lambda plan: plan.regulation)
    plain = [
        {re.sub(r"[^a-z0-9]+", " ", c.course_name.lower()).strip(): c for c in plan.courses if c.semester}
        for plan in (older, newer)
    ]
    for title, here, there in (
        (f"Core courses only in {newer.regulation}", plain[1], plain[0]),
        (f"Core courses only in {older.regulation}", plain[0], plain[1]),
    ):
        names = [f"{c.course_name} (semester {c.semester})" for key, c in here.items() if key not in there]
        more = f" and {len(names) - 15} more" if len(names) > 15 else ""
        if names:
            found.direct = f"{found.direct}\n\n**{title}**: {', '.join(names[:15])}{more}"
    return found


# ---------------------------------------------------------------------------------------------------------------------
# Courses


_COURSE_WORDS = _WORDS | set(
    "hard harder hardest tough tougher toughest easy easier easiest difficult difficulty better best score scoring "
    "useful interesting important worth choose pick prefer recommend recommended suggest good take study should can "
    "elective electives core paper papers l-t-p ltp hours hour lab theory practical come comes when will be learn "
    "learning exam exams question questions past previous pyq pyqs to than from i'm me my".split()
)


# These begin or end the names of courses: "machine learning", "theory of computation", "human rights".
_IN_NAMES = set("learning theory lab practical core complete to exam exams structure important question papers".split())


async def _courses(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Compare os and daa", "does os have more credits than daa" and "which is easier, os or daa"."""
    compares = _COMPARES.search(text) and (
        re.search(r"\b(?:compar\w*|differ\w*|vs|versus|than|same|equal|better|best)\b", text)
        or _MORE.search(text)
        or _LESS.search(text)
        or _JUDGED.search(text)
    )
    if not compares or not user.department_code:
        return None
    if re.search(r"\b(?:syllabus|units?|topics?|teach\w*|class(?:es)?|time ?table|notes?|quiz\w*|semesters?)\b", text):
        return None
    known = await course_names.courses_of(db, user, user.department_code)
    plain = re.sub(r"[?!()\"]", " ", text)
    found: list[course_names.Course] = []
    joined = {pair for course in known for pair in course_names.around_and(course.name)}
    for piece in re.split(r"\s*,\s*|\s+(?:and|or|vs\.?|versus|than|with|to|n)\s+", kept(plain, joined)):
        piece = loose(piece)
        if not _left(piece, _COURSE_WORDS - _IN_NAMES):
            continue
        match = course_names.find(piece, known, lambda word: word in _COURSE_WORDS and word not in _IN_NAMES)
        if match.sure < 2 or _left(match.text.replace("@", " "), _COURSE_WORDS):
            return None
        semester = lookup_service.current_semester(user.batch_year, today) if user.batch_year else None
        chosen = course_names.meant(match.courses, user.regulation_year, semester)
        if not chosen:
            return None
        found.append(chosen[0])
    found = list({course.code: course for course in found}.values())
    if not 2 <= len(found) <= 4:
        return None
    rows: list[tuple[CurriculumCourse, Document]] = []
    for course in found:
        item = CurriculumCourse
        row = await db.execute(
            select(item, Document)
            .join(Document, Document.id == item.document_id)
            .where(
                reader_scope(user),
                item.course_code == course.code,
                item.department_code == course.programme,
                item.regulation_year == course.regulation,
            )
            .limit(1)
        )
        if (one := row.first()) is None:
            return None
        rows.append((one[0], one[1]))
    return _side_by_side(rows, text, await pyq_service.papers_held(db, user))


def _side_by_side(rows: Sequence[tuple[CurriculumCourse, Document]], text: str, papers: dict[str, int]) -> Found:
    evidence: list[Evidence] = []
    marks = [
        _mark(evidence, evidence_from(document, item.source_page or 1, "Course list", lookup_service.course_line(item)))
        for item, document in rows
    ]
    names = [item.course_name for item, _ in rows]
    credits = {item.course_name: int(item.credits) for item, _ in rows if item.credits is not None}
    about_papers = re.search(r"\b(?:papers?|pyqs?|questions?)\b", text) is not None
    held = {name: papers.get(name.lower(), 0) for name in names}
    judged = _JUDGED.search(text) is not None
    openings = []
    if judged:
        openings.append("Nobody rates the courses in my records, so I can't say which one is better or easier.")
    if about_papers and any(held.values()):
        openings.append(_yes_or_no(text, held, names) + _verdict(held, text, "past papers here"))
    if len(credits) == len(rows) and (re.search(r"\bcredits?\b", text) or not openings):
        openings.append(_yes_or_no(text, credits, names) + _verdict(credits, text))
    opening = " ".join(openings) + (" What they do say:" if judged and len(openings) == 1 else "")
    listing = [
        ["Code", *(f"{item.course_code} {mark}" for (item, _), mark in zip(rows, marks, strict=True))],
        ["Credits", *(f"{item.credits.normalize():f}" if item.credits is not None else "\u2013" for item, _ in rows)],
        ["L-T-P", *(lookup_service.hours_of(item) or "\u2013" for item, _ in rows)],
        ["Semester", *(str(item.semester or "elective") for item, _ in rows)],
        ["Past papers here", *(str(held[name]) for name in names)],
    ]
    choices = [f"Syllabus of {name}" for name in names[:2]]
    choices += [f"Important topics for {name}" for name in names[:2] if held[name]]
    text = "\n".join([opening, "", *table(["", *names], listing)])
    return Found(evidence, direct=text, settled=True, computed=True, choices=choices)


# ---------------------------------------------------------------------------------------------------------------------
# Dates


_BETWEEN = re.compile(r"\bbetween (?P<first>.+?) (?:and|to|&) (?P<second>.+)$")
_HOW_LONG = re.compile(r"\b(?:how (?:many|much|long|far)|gap|days|weeks|time|difference|duration)\b")
# "Difference between mid sem and end sem" asks what they are, not for the days between them.
_TWO_EXAMS = re.compile(
    r"^(?:what(?:'s| is| are)? )?(?:the )?differences?(?: is there)? between .*\b(?:sems?|exams?|terms?)\b"
)
_ORDER = re.compile(
    r"\b(?:which|what|who)(?: one)?(?: of (?:these|them|the two))?(?: (?:is|are|comes?|will (?:be|come)|happens?|falls?"
    r"|starts?|begins?|has))*(?: (?:coming|the|held|closer|due))*"
    r" (?:first|earlier|earliest|next|sooner|soonest|last|later|latest|nearer|before)\b|\b(?:first|earlier|sooner)$"
)
_THAN = re.compile(
    r"^(?:is|are|does|do|will|did) (?P<first>.+?) (?:(?:come|comes|be|start|starts|happen|fall|held|begin|there) )?"
    r"(?P<how>before|after|earlier than|later than|sooner than) (?P<second>.+)$"
)
_LITTLE = re.compile(r"^(?:(?:the|my|our|is|are|on|and|or|start of|date of|day of|when|does|do|a|an|of|in) )+")


async def _dates(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Which comes first, pongal or republic day", "is the os quiz before pongal", "days between mid and end sem"."""
    calendar = await calendar_service.current(db, user)
    if calendar is None:
        return None
    group = group_of(user.batch_year, today)
    if _TWO_EXAMS.match(text) and not re.search(r"\b(?:days?|weeks?|dates?|gap|time)\b", text):
        return None
    between, than = _BETWEEN.search(text), _THAN.match(text)
    if between and _HOW_LONG.search(text[: between.start()]):
        phrases = [between["first"], between["second"]]
    elif than:
        phrases = [than["first"], than["second"]]
    elif _ORDER.search(text):
        phrases = [one for one in re.split(rf"{AND}", _ORDER.sub(" , ", text)) if one and one.strip(" ,")]
        between = None
    else:
        return None
    if not 2 <= len(phrases) <= 4:
        return None
    evidence: list[Evidence] = []
    dates: list[tuple[str, date, time | None, str]] = []
    for phrase in phrases:
        plain = _LITTLE.sub("", re.sub(r"[,?.!]", " ", phrase).strip() + " ").strip()
        if not plain:
            return None
        if found := calendar_reader.dated(calendar, plain, today, group):
            name, day = found
            dates.append((name, day, None, _mark(evidence, calendar.evidence([day])[0])))
        elif known := (
            await class_service.dated(db, user, plain, today) or await event_service.dated(db, plain, today)
        ):
            dates.append((known[0], known[1], known[2], _mark(evidence, known[3])))
        else:
            return None

    def say(one: tuple[str, date, time | None, str]) -> str:
        name, day, clock, mark = one
        return f"{name}: {say_date(day)}{f', {clock:%H:%M}' if clock else ''} {mark}"

    order = sorted(dates, key=lambda one: (one[1], one[2] or time(23, 59)))
    first, last = order[0], order[-1]
    days = (last[1] - first[1]).days
    apart = f"{days} day{'s' if days != 1 else ''}"
    if between:
        held = len(calendar.class_days(group, first[1].fromordinal(first[1].toordinal() + 1), last[1])) if days else 0
        held -= 1 if days and last[1] in calendar.class_days(group) else 0
        whose = f" for {GROUPS[group]}" if group and calendar.counts else ""
        opening = f"**{apart}** lie between {first[0]} and {last[0]}, with {held} class days{whose} in between."
    elif days == 0 and not (first[2] and last[2] and first[2] != last[2]):
        opening = "Both are on the same day." if len(dates) == 2 else "They are all on the same day."
    elif than:
        right = (dates[0][1] < dates[1][1]) == (than["how"] not in ("after", "later than"))
        opening = f"{'Yes' if right else 'No'}. **{first[0][0].upper()}{first[0][1:]}** comes first, {apart} earlier."
    else:
        opening = f"**{first[0][0].upper()}{first[0][1:]}** comes first" + (f", {apart} earlier." if days else ".")
    lines = [opening, "", *(f"- {line[0].upper()}{line[1:]}" for line in map(say, order))]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


# ---------------------------------------------------------------------------------------------------------------------
# Topics of the past papers


_ASKED_MORE = re.compile(
    r"\b(?:asked|come|comes|came|repeated|repeats?|appears?|appeared|frequent\w*|important)\b.*\b(?:more|most|often)\b"
    r"|\b(?:more|most)\b.*\b(?:asked|important|repeated|frequent\w*|questions?|pyqs?|weightage|marks)\b"
    r"|\b(?:number|count) of (?:past )?(?:questions?|pyqs?)\b"
)
_TOPIC_WORDS = set(
    """which what topic topics chapter chapters is are was were the a an more most often asked come comes came
    repeated repeats repeat appears appear appeared frequent frequently important questions question pyq pyqs
    number count of on from in for has have does do past previous papers paper exam exams there compare compared
    between and or than vs versus one two these them weightage marks get gets carries carry about how many year
    years to be will with mostly usually likely it""".split()
)


async def _topics(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Which is asked more, deadlock or paging": counted in the past papers."""
    if not _ASKED_MORE.search(text) or not re.search(r"\b(?:or|than|vs|versus|between|and)\b", text):
        return None
    course, text = await paper_facts.within(db, user, text)
    pieces = []
    for piece in re.split(r"\s*,\s*|\s+(?:and|or|vs\.?|versus|than)\s+", text):
        words = piece.split()
        while words and words[0].strip("?.") in _TOPIC_WORDS:
            words.pop(0)
        while words and words[-1].strip("?.") in _TOPIC_WORDS:
            words.pop()
        if words:
            pieces.append(" ".join(words).strip("?."))
    if not 2 <= len(pieces) <= 4 or any(len(piece.split()) > 5 for piece in pieces):
        return None
    counted = {}
    for piece in pieces:
        rows = await pyq_service.tally(db, user, piece, course)
        if not rows:
            return None
        counted[piece] = rows
    evidence: list[Evidence] = []
    lines = []
    sizes = {f"{topic[0].upper()}{topic[1:]}": len(rows) for topic, rows in counted.items()}
    for topic, rows in counted.items():
        papers = list({row[1].id: row for row in rows}.values())
        marks = "".join(
            _mark(evidence, evidence_from(row[2], 1, "Question paper", f"{pyq_service.name_of(row[1])}: {topic}"))
            for row in papers[:3]
        )
        worth = sum(row[0].marks or 0 for row in rows)
        name = f"{topic[0].upper()}{topic[1:]}"
        lines.append(
            [f"**{name}** {marks}", rows[0][1].subject_name, str(len(rows)), str(len(papers)), str(worth or "\u2013")]
        )
    opening = f"{_verdict(sizes, text, 'past questions')} Counted in the papers I have:"
    note = "This shows what came before, not what will come."
    text = "\n".join([opening, "", *table(["Topic", "Course", "Questions", "Papers", "Marks"], lines), "", note])
    choices = [f"Questions on {topic}" for topic in counted][:3]
    return Found(evidence, direct=text, settled=True, computed=True, choices=choices)


# ---------------------------------------------------------------------------------------------------------------------
# Places


_CLOSER = re.compile(r"\b(?:closer|closest|nearer|nearest|farther|farthest|further|furthest)\b")
_PLACE_WORDS = set("closer closest nearer nearest farther farthest further furthest or than more both".split())


def _closer(text: str, here: place_service.Here | None) -> Found | None:
    """ "Which is closer to ab3, the library or the canteen"."""
    if not _CLOSER.search(text) or not re.search(r"\b(?:or|than|and)\b", text):
        return None
    said = place_service.read(text)
    if said.left - _PLACE_WORDS or len(said.places) + bool(said.kind) < 2:
        return None
    start = next((place for place, at in said.places if re.search(r"\b(?:to|from)(?: the)?\s*$", said.text[:at])), None)
    ends = [place for place, _ in said.places if place is not start]
    if len(ends) + bool(said.kind) < 2:
        return None
    origin: Any = start or here
    if origin is None:
        choices = [f"{text.strip(' ?')} from {name}" for name in ("AB1", "AB2", "AB3", "the main gate")]
        return Found(ask="From where?", choices=choices, locate=True)
    if said.kind and (near := place_service.nearest(said.kind, origin, said.who)) and near not in ends:
        ends.append(near)  # "The library or the canteen": the canteen that is closest.
    return place_service.closest(origin, ends, bool(re.search(r"\b(?:farther|farthest|further|furthest)\b", text)))


# ---------------------------------------------------------------------------------------------------------------------
# One course in several curricula


_ONE_COURSE_WORDS = set(
    """is are the a an same different differ differs difference differences between compare compared comparison and or
    vs versus with for of in to do does have has syllabus syllabi course subject portion portions content contents units
    topics both all what whats what's which how much many it as similar alike common regulation regulations
    curriculum scheme batch old new students branch branches department departments credits credit code""".split()
)


async def _one_course(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Is the os syllabus the same for cse and ai": one course, as each curriculum prints it."""
    if not (_COMPARES.search(text) or _SHARED.search(text)):
        return None
    years = list(dict.fromkeys(re.findall(r"\b(20[12]\d)\b", text)))
    rest = re.sub(r"\b20[12]\d\b", " ", text)
    codes = list(dict.fromkeys(NAMES[one] for one in re.findall(rf"\b({CODES})\b(?!['.])", rest)))
    titles = await lookup_service.programme_titles(db, user)
    programmes = [match_programme(code, dict.fromkeys(titles, "")) for code in codes]
    if None in programmes or not (2 <= len(codes) <= 4 or (2 <= len(years) <= 3 and len(codes) < 2)):
        return None
    own = match_programme(user.department_code, dict.fromkeys(titles, ""))
    wanted = [(one, years[0] if len(years) == 1 else None) for one in programmes if one]
    if len(years) > 1:
        wanted = [(one, year) for one in [*programmes, own][:1] if one for year in years]
    rest = re.sub(rf"\b(?:{CODES})\b", " ", rest)
    known = await course_names.courses_of(db, user, wanted[0][0]) if wanted else []
    match = course_names.find(re.sub(r"[?!,()\"]", " ", rest), known, lambda word: word in _ONE_COURSE_WORDS)
    # One word such as "probability" names a course only when a course is asked about.
    enough = 1 if re.search(r"\b(?:syllabus|portions?|courses?|subjects?|topics|units)\b", text) else 2
    if match.sure < enough or _left(match.text.replace("@", " "), _ONE_COURSE_WORDS):
        return None
    held: list[tuple[Printed, CurriculumCourse]] = []
    for programme, year in wanted:
        plan = await curriculum(db, user, programme, year, titles)
        if plan is None:
            return None
        fits = course_names.find(match.phrase, await course_names.courses_of(db, user, programme), lambda word: False)
        names = {one.name for one in course_names.meant(fits.courses, plan.regulation, None)}
        item = next((one for one in plan.courses if one.course_name in names), None)
        if item is None:
            return Found(missing=f"{plan.name} has no course called {match.phrase}", final=True)
        held.append((plan, item))
    return await _printed_side_by_side(db, held, text)


async def _printed_side_by_side(db: AsyncSession, held: Sequence[tuple[Printed, CurriculumCourse]], text: str) -> Found:
    evidence: list[Evidence] = []
    # "Is it the same" gets a yes or a no, and "compare them" doesn't.
    yes, no = ("Yes, ", "No, ") if re.match(r"(?:is|are|does|do|has|have)\b", text) else ("", "")
    marks = [
        _mark(
            evidence, evidence_from(plan.document, one.source_page or 1, "Course list", lookup_service.course_line(one))
        )
        for plan, one in held
    ]
    printed = [await lookup_service.syllabus_of(db, one) for _, one in held]
    plain = [re.sub(r"[^a-z0-9]+", " ", " ".join(text for _, text in units).lower()).strip() for units in printed]
    names, codes = listed([plan.name for plan, _ in held]), {one.course_code for _, one in held}
    if len(codes) == 1:
        opening = (
            f"{yes}{names} share the course {held[0][1].course_name} ({codes.pop()}), so its syllabus is the same."
        )
    elif all(plain) and len(set(plain)) == 1:
        opening = f"{yes or 'The course has two codes, but '}the printed syllabus is the same in {names}."
    elif all(plain):
        opening = f"{no}{names} have courses of their own, and each has its own syllabus."
    else:
        opening = f"{names} have different courses, and not every syllabus is printed."
    listing = [
        ["Course", *(f"{one.course_name} {mark}" for (_, one), mark in zip(held, marks, strict=True))],
        ["Code", *(one.course_code for _, one in held)],
        ["Credits", *(f"{one.credits.normalize():f}" if one.credits is not None else "\u2013" for _, one in held)],
        ["L-T-P", *(lookup_service.hours_of(one) or "\u2013" for _, one in held)],
        ["Semester", *(str(one.semester or "elective") for _, one in held)],
    ]
    lines = [opening, "", *table(["", *(plan.name for plan, _ in held)], listing)]
    shown = held[:1] if len(set(plain)) == 1 else held
    for (plan, one), units in list(zip(held, printed, strict=True))[: len(shown)]:
        if units:
            text = "\n\n".join(body for _, body in units)
            mark = _mark(evidence, evidence_from(plan.document, units[0][0], f"{one.course_code} syllabus", text))
            lines += ["", f"**{plan.name}, {one.course_code}** {mark}", "", text]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


async def asked_about(
    db: AsyncSession, user: CurrentUser, text: str, today: date, here: place_service.Here | None
) -> Found | None:
    return (
        _closer(text, here)
        or await _dates(db, user, text, today)
        or await _one_course(db, user, text)
        or await _credits(db, user, text, today)
        or await _topics(db, user, text)
        or await _courses(db, user, text, today)
    )
