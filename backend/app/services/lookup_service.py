"""Exact lookups in the stored records. Every query starts from what the reader may open."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CurriculumChunk, CurriculumCourse, Document, ExamEntry
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services.programmes import course_score, degree_of, match_programme
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
EXAM_NAMES = {"midterm": "Midterm", "end_semester": "End semester", "missed_midterm": "Missed midterm"}
MIN_COURSE_SCORE = 0.7


@dataclass
class Found:
    evidence: list[Evidence] = field(default_factory=list)
    # The answer in words, made from the records alone, with evidence numbers in brackets.
    direct: str | None = None
    # Something the reader has to say before the records can be read, with ready choices.
    ask: str | None = None
    choices: list[str] = field(default_factory=list)
    # Why nothing was found.
    missing: str | None = None
    # The question named an exact thing that does not exist, so a wider search could only mislead.
    final: bool = False
    # The direct answer settles the question, so a language model has nothing to add.
    settled: bool = False
    # Something named in the question, such as a course, was not recognised.
    unsure: bool = False


def listed(values: Sequence[Any], word: str = "and") -> str:
    texts = [str(value) for value in values]
    return texts[0] if len(texts) == 1 else f"{', '.join(texts[:-1])} {word} {texts[-1]}"


def best(rows: Sequence[Any], score: Any) -> list[Any]:
    """The rows that fit best, when any fits well enough."""
    scored = [(score(row), row) for row in rows]
    top = max((value for value, _ in scored), default=0)
    return [row for value, row in scored if value >= MIN_COURSE_SCORE and value >= top - 0.02]


def current_semester(batch_year: int, today: date) -> int:
    """Odd semesters run from June to November, even ones from December."""
    started = today.year if today.month >= 6 else today.year - 1
    return (started - batch_year) * 2 + (1 if 6 <= today.month <= 11 else 2)


def _code_in(course: str | None) -> str | None:
    """The course code in "23CIE301", "23 cie 301" or "23CIE301 Geotechnical Engineering"."""
    found = re.search(r"\b\d{2}\s?[A-Z]{2,4}\s?\d{3}[A-Z]?\b", course or "", re.IGNORECASE)
    return _compact(found[0]) if found else None


def _compact(text: str) -> str:
    return re.sub(r"\s", "", text).upper()


def _fits(item: ExamEntry, wanted: Lookup) -> bool:
    programme = (
        match_programme(wanted.programme, {name: name for name in item.programmes}) if wanted.programme else "any"
    )
    return programme is not None and wanted.batch_year in (None, item.batch_year)


async def exams(db: AsyncSession, user: CurrentUser, wanted: Lookup, today: date) -> Found:
    entry = ExamEntry
    query = select(entry, Document).join(Document, Document.id == entry.document_id).where(reader_scope(user))
    if (wanted.degree and degree_of(wanted.degree) != "BTech") or not (rows := (await db.execute(query)).all()):
        return Found(missing="No exam dates for that programme are stored as records")
    latest = max(item.academic_year for item, _ in rows)
    rows = [row for row in rows if row[0].academic_year == latest]
    if code := _code_in(wanted.course):
        rows = [row for row in rows if code in _compact(row[0].course)]
        if not any(_fits(row[0], wanted) for row in rows):
            # The code says which course is meant, so a programme or batch that contradicts it was a wrong guess.
            wanted = wanted.model_copy(update={"programme": None, "batch_year": None, "semester": None})
    known = {programme: programme for item, _ in rows for programme in item.programmes}
    programme = match_programme(wanted.programme or user.department_code, known)
    if wanted.programme and programme is None:
        return Found(missing=f"No exam dates for {wanted.programme} are stored as records")
    batch = wanted.batch_year
    if batch is None and wanted.semester:
        started = today.year if today.month >= 6 else today.year - 1
        batch = started - (wanted.semester + 1) // 2 + 1
    if batch is None and not wanted.programme and not wanted.course:
        batch = user.batch_year
    if programme and not (wanted.course and not wanted.programme):
        rows = [row for row in rows if programme in row[0].programmes]
    if batch:
        rows = [row for row in rows if row[0].batch_year == batch]
    if wanted.exam_type:
        rows = [row for row in rows if row[0].exam_type == wanted.exam_type]
    else:
        rows = [row for row in rows if row[0].exam_type != "missed_midterm"]
    if wanted.course:
        course = wanted.course

        def score(row: Any) -> float:
            text = row[0].course
            if code := _code_in(course):
                return 1 if code in _compact(text) else 0
            name = " ".join(word for word in text.replace("/", " ").split() if not word[:2].isdigit())
            return course_score(course, None, name.strip(" -\u2013"))

        rows = best(rows, score)
    if not rows:
        about = " ".join(filter(None, [wanted.course, programme, f"{batch} batch" if batch else None]))
        return Found(
            missing=f"No exam date for {about or 'that'} is in the {latest} schedules",
            final=bool(_code_in(wanted.course)),
        )
    batches = sorted({item.batch_year for item, _ in rows}, reverse=True)
    if len(batches) > 1 and not wanted.course:
        kind = f" {EXAM_NAMES[wanted.exam_type].lower()}" if wanted.exam_type else ""
        choices = [f"{programme or 'BTech'} {year} batch{kind} exam dates" for year in batches]
        return Found(ask="Which batch? The year is the year of admission.", choices=choices)
    pages: dict[tuple[UUID, int], tuple[Document, list[ExamEntry]]] = {}
    for item, document in sorted(rows, key=lambda row: (row[0].exam_date, row[0].session)):
        pages.setdefault((document.id, item.page_number), (document, []))[1].append(item)
    evidence = []
    for (_, page), (document, items) in pages.items():
        first = items[0]
        kind = EXAM_NAMES[first.exam_type]
        lines = [f"{first.degree} {first.batch_year} batch, {kind} exams {first.academic_year}"]
        if any(item.from_scan for item in items):
            lines.append("Read from a scanned page. Dates should be confirmed on the original.")
        lines += [
            f"{item.exam_date:%A} {item.exam_date.day} {item.exam_date:%B %Y}"
            + (f", {item.session}" if item.session else "")
            + f": {'/'.join(item.programmes)}: {item.course}"
            for item in items
        ]
        evidence.append(evidence_from(document, page, "Exam schedule", "\n".join(dict.fromkeys(lines))))
    return Found(evidence[:6], direct=_say_exams(list(pages.values())[:6]))


SCANNED = "This was read from a scanned page, so check the original before the exam."


def _say_exams(pages: list[tuple[Document, list[ExamEntry]]]) -> str:
    rows = [(number, item) for number, (_, items) in enumerate(pages, 1) for item in items]
    unique = {(i.exam_date, i.session, i.course, i.batch_year, i.exam_type): (n, i) for n, i in rows}
    rows = sorted(unique.values(), key=lambda row: (row[1].exam_date, row[1].session))
    several = len({(item.batch_year, item.exam_type) for _, item in rows}) > 1

    def when(item: ExamEntry) -> str:
        return f"{item.exam_date:%A} {item.exam_date.day} {item.exam_date:%B %Y}"

    def exam(item: ExamEntry) -> str:
        return f"{EXAM_NAMES[item.exam_type].lower()} of the {item.batch_year} batch"

    if len(rows) == 1:
        number, item = rows[0]
        session = f", {item.session}" if item.session else ""
        text = f"The {exam(item)} for {item.course} is on **{when(item)}**{session} [{number}]."
    else:
        sources = "".join(f"[{number}]" for number in sorted({number for number, _ in rows}))
        opening = "These are the exam dates" if several else f"These are the {exam(rows[0][1])} exams"
        heads = ["Date", "Session", "Course", *(["Exam"] if several else [])]
        table = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
        for _, item in rows:
            cells = [when(item), item.session, item.course.replace("|", "/"), *([exam(item)] if several else [])]
            table.append("| " + " | ".join(cells) + " |")
        text = "\n".join([f"{opening}: {sources}", "", *table])
    if any(item.from_scan for _, item in rows):
        text += f"\n\n{SCANNED}"
    return text


async def programme_titles(db: AsyncSession, user: CurrentUser) -> dict[str, dict[str, str]]:
    """{department code: {regulation year: document title}} for the curricula the reader may open."""
    rows = await db.execute(
        select(Document.title, Document.filename, Document.metadata_json)
        .where(reader_scope(user), Document.doc_type == "curriculum")
        .order_by(Document.created_at)
    )
    titles: dict[str, dict[str, str]] = {}
    for title, filename, metadata in rows:
        titles.setdefault(metadata["department_code"], {})[str(metadata["regulation_year"])] = title or filename
    return titles


async def courses(db: AsyncSession, user: CurrentUser, wanted: Lookup) -> Found:
    course = CurriculumCourse
    titles = await programme_titles(db, user)
    known = {code: max(years.items())[1] for code, years in titles.items()}
    programme = match_programme(wanted.programme, known, wanted.degree)
    code = _code_in(wanted.course)
    if wanted.programme and programme is None and not code:
        return Found(missing=f"No curriculum for {wanted.programme} has been added")
    if programme is None and not code:
        programme = match_programme(user.department_code, known)
    query = select(course, Document).join(Document, Document.id == course.document_id).where(reader_scope(user))
    query = query.order_by(course.regulation_year.desc(), course.source_page)
    if code:
        query = query.where(course.course_code == code)
    rows = []
    if programme:
        rows = list((await db.execute(query.where(course.department_code == programme))).all())
    if not rows and (code or not programme):
        # The code says which course is meant, whatever programme was guessed.
        programme = None
        rows = list((await db.execute(query)).all())
    if wanted.course and not code:
        rows = best(rows, lambda row: course_score(wanted.course or "", row[0].course_code, row[0].course_name))
    # A batch follows the regulation in force when it was admitted.
    in_force = wanted.regulation_year or wanted.batch_year
    regulation = str(in_force) if in_force else None
    years = sorted({row[0].regulation_year for row in rows}, reverse=True)
    if not rows:
        about = f"{wanted.course} is not" if wanted.course else "Those courses are not"
        where = f" for {programme}" if programme else ""
        return Found(missing=f"{about} in the curricula that have been added{where}", final=bool(code))
    if regulation is None:
        # The reader's own regulation comes first, but only for their own programme.
        own = user.regulation_year if programme in (None, match_programme(user.department_code, known)) else None
        regulation = own if own in years else years[0]
    elif regulation not in years:
        # A batch year is often given in place of the regulation, which stays in force until the next one.
        regulation = next((year for year in years if year <= regulation), years[0])
    rows = [row for row in rows if row[0].regulation_year == regulation]
    if wanted.course:
        return await _course_details(db, user, rows, titles, wanted.about)
    if wanted.semester:
        rows = [row for row in rows if row[0].semester == wanted.semester]
    if wanted.course_type:
        of_type = [row for row in rows if row[0].course_type == wanted.course_type]
        if len(of_type) == len(rows):
            wanted = wanted.model_copy(update={"course_type": None})  # Nothing was left out, so nothing needs saying.
        rows = of_type
    if wanted.labs_only:
        rows = [row for row in rows if row[0].practical_hours]
    if not wanted.semester and not wanted.course_type and not wanted.labs_only:
        rows = [row for row in rows if row[0].semester]
    if not rows:
        return Found(missing=f"No matching courses are listed in the {programme} {regulation} curriculum")
    pages: dict[tuple[UUID, int], tuple[Document, list[CurriculumCourse]]] = {}
    for item, document in rows:
        pages.setdefault((document.id, item.source_page or 1), (document, []))[1].append(item)
    evidence = []
    for (_, page), (document, items) in pages.items():
        heading = f"{document.title or document.filename}, {regulation} regulation: courses listed on page {page}"
        evidence.append(evidence_from(document, page, "Course list", "\n".join([heading, *map(_course_line, items)])))
    listed = [(number, item) for number, (_, items) in enumerate(list(pages.values())[:8], 1) for item in items]
    return Found(evidence[:8], direct=_say_courses(listed, f"{programme} {regulation}", wanted))


def _hours(course: CurriculumCourse) -> str:
    if course.lecture_hours is None:
        return ""
    return f"{course.lecture_hours}-{course.tutorial_hours}-{course.practical_hours}"


def _credits(course: CurriculumCourse) -> str:
    return f"{course.credits.normalize():f}" if course.credits is not None else ""


def _say_courses(rows: list[tuple[int, CurriculumCourse]], programme: str, wanted: Lookup) -> str:
    kinds = {"PE": "professional electives", "NPE": "open and free electives", "core": "core courses"}
    kind = kinds.get(wanted.course_type or "", "courses")
    where = f"Semester {wanted.semester} of {programme}" if wanted.semester else f"The {programme} curriculum"
    sources = "".join(f"[{number}]" for number in sorted({number for number, _ in rows}))
    table = ["| Code | Course | L-T-P | Credits |", "|---|---|---|---|"]
    table += [f"| {c.course_code} | {c.course_name} | {_hours(c)} | {_credits(c)} |" for _, c in rows]
    return "\n".join([f"{where} has {len(rows)} {kind}: {sources}", "", *table])


def _course_line(course: CurriculumCourse) -> str:
    parts = [f"{course.course_code} {course.course_name}"]
    parts.append(
        f"semester {course.semester}" if course.semester else course.elective_group_id or "semester not stated"
    )
    if course.lecture_hours is not None:
        parts.append(f"L-T-P {course.lecture_hours}-{course.tutorial_hours}-{course.practical_hours}")
    parts.append(f"{course.credits.normalize():f} credits" if course.credits is not None else "credits not stated")
    if course.course_type != "core":
        parts.append(f"type {course.course_type}")
    if course.ltpc_anomaly:
        parts.append("the printed hours and credits do not add up")
    return "; ".join(parts)


async def _course_details(
    db: AsyncSession, user: CurrentUser, rows: list[Any], titles: dict[str, dict[str, str]], about: str | None
) -> Found:
    said: list[str] = []
    evidence: list[Evidence] = []
    seen: set[str] = set()
    for item, document in rows:
        line = _course_line(item)
        if line in seen or len(seen) >= 3:
            continue  # The same course in several programmes needs saying once.
        seen.add(line)
        programme = titles[item.department_code][item.regulation_year]
        stated = item.prerequisites_raw
        about_course = f"{programme}, {item.regulation_year} regulation\n{line}"
        text = about_course if stated else f"{about_course}\nPrerequisites: none are stated in the document"
        evidence.append(evidence_from(document, item.source_page or 1, "Course list", text))
        mark = f"[{len(evidence)}]"
        if stated:
            text = f"{about_course}\nPrerequisites: {stated}"
            page = item.prerequisites_page or item.source_page or 1
            evidence.append(evidence_from(document, page, f"{item.course_code} prerequisites", text))
        name = f"{item.course_name} ({item.course_code})"
        of = "" if item.department_code == user.department_code else f" of {programme}"
        if about == "prerequisites":
            said.append(
                f"{name} needs: {stated} [{len(evidence)}]."
                if stated
                else f"The curriculum states no prerequisites for {name} {mark}."
            )
        elif about is None and item.credits is not None:
            hours = f" (L-T-P {_hours(item)})" if _hours(item) else ""
            when = f" and is in semester {item.semester}" if item.semester else ""
            amount = f"**{_credits(item)} credit{'' if item.credits == 1 else 's'}**"
            said.append(f"{name} has {amount}{hours}{when}, in the {item.regulation_year} regulation{of} {mark}.")
        units = await db.scalars(
            select(CurriculumChunk)
            .where(CurriculumChunk.course_id == item.id, CurriculumChunk.chunk_type == "syllabus_unit")
            .order_by(CurriculumChunk.metadata_json["unit_number"].as_integer())
        )
        by_page: dict[int, list[str]] = {}
        for unit in units:
            by_page.setdefault(unit.page_number, []).append(unit.content)
        evidence += [
            evidence_from(document, page, f"{item.course_code} syllabus", "\n".join(contents))
            for page, contents in by_page.items()
        ]
    return Found(evidence[:8], direct="\n\n".join(said) or None)


def evidence_from(document: Document, page: int, section: str, content: str) -> Evidence:
    return Evidence(document.id, document.title or document.filename, page, section, content, document.source_url)
