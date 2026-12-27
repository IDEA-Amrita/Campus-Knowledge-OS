"""Exact lookups in the stored records. Every query starts from what the reader may open."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import CurriculumChunk, CurriculumCourse, Document, ExamEntry
from app.processing.curriculum.syllabus import NONE_STATED
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services.programmes import course_score, degree_of, match_programme
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
EXAM_NAMES = {"midterm": "Midterm", "end_semester": "End semester", "missed_midterm": "Missed midterm"}
MIN_COURSE_SCORE = 0.7
SURE_COURSE_SCORE = 0.85
FINAL_PROJECT = "final year project"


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
    # What a follow-up question may refer to.
    noted: dict[str, Any] | None = None
    # Something named in the question, such as a course, was not recognised.
    unsure: bool = False
    # It would be another answer if the reader's position was known.
    locate: bool = False
    # Worked out from the evidence, such as the days of a study plan, so its dates are not all in there.
    computed: bool = False
    # The past questions that are listed, in their order.
    questions: list[str] = field(default_factory=list)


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


def _scored(printed: str, course: str) -> float:
    """How well a printed exam, such as "23CSE211 - Design and Analysis of Algorithms", fits the course asked about."""
    if code := _code_in(course):
        return 1 if code in _compact(printed) else 0
    name = " ".join(word for word in printed.replace("/", " ").split() if not word[:2].isdigit())
    return course_score(course, None, name.strip(" -\u2013"))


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
    if wanted.course and not code and not wanted.programme and not batch and programme and user.batch_year:
        # "When is daa end sem" means the reader's own exam, not that of another programme with a like name.
        batch = user.batch_year
        mine = [row for row in rows if programme in row[0].programmes and row[0].batch_year == batch]
        if not any(_scored(row[0].course, wanted.course) >= SURE_COURSE_SCORE for row in mine):
            named = {"midterm": "midterm", "end_semester": "end semester"}.get(wanted.exam_type or "", "exam")
            return Found(missing=f"The {latest} schedules have no {named} date of {wanted.course} for your batch")
        rows = mine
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
        rows = best(rows, lambda row: _scored(row[0].course, course))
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
    ahead = [row for row in rows if row[0].exam_date >= today]
    if ahead and len(ahead) < len(rows) and not wanted.exam_type and not wanted.course:
        rows = ahead  # Midterms that are over don't help someone who asks for the exam dates.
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
    return Found(evidence[:6], direct=_say_exams(list(pages.values())[:6], today))


SCANNED = "This was read from a scanned page, so check the original before the exam."


def _say_exams(pages: list[tuple[Document, list[ExamEntry]]], today: date) -> str:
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
        verb = "was" if item.exam_date < today else "is"
        text = f"The {exam(item)} for {item.course} {verb} on **{when(item)}**{session} [{number}]."
    else:
        sources = "".join(f"[{number}]" for number in sorted({number for number, _ in rows}))
        opening = "These are the exam dates" if several else f"These are the {exam(rows[0][1])} exams"
        if rows[-1][1].exam_date < today:
            opening = f"These exams are over. {opening.replace('are the', 'were the', 1)}"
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
    unsure = False
    project = (wanted.course or "").lower() in (FINAL_PROJECT, "project")
    if project:
        # It is printed as phases over the last semesters, not under this name.
        rows = [row for row in rows if row[0].semester and re.search(r"\bproject\b", row[0].course_name, re.IGNORECASE)]
        ends = max((row[0].semester or 0 for row in rows), default=0)
        rows = [
            row for row in rows if (row[0].semester or 0) >= ends - 2 and "management" not in row[0].course_name.lower()
        ]
        rows = [row for row in rows if row[0].semester == wanted.semester] or rows
        rows.sort(key=lambda row: row[0].semester or 0)
    elif wanted.course and not code:
        if in_force := wanted.regulation_year or wanted.batch_year:
            # A regulation that is named comes before a closer name in another one.
            earlier = [row[0].regulation_year for row in rows if row[0].regulation_year <= str(in_force)]
            named = [row for row in rows if row[0].regulation_year == max(earlier, default="")]
            if any(course_score(wanted.course, None, row[0].course_name) >= SURE_COURSE_SCORE for row in named):
                rows = named
        scored = [(course_score(wanted.course, None, row[0].course_name), row) for row in rows]
        rows = best(rows, lambda row: course_score(wanted.course or "", None, row[0].course_name))
        unsure = bool(rows) and max(score for score, _ in scored) < SURE_COURSE_SCORE
        if not rows and programme and not wanted.programme and not wanted.topic:
            everywhere = [row._tuple() for row in await db.execute(query)]
            mine = [row for row in everywhere if row[0].department_code == programme]
            if elsewhere := _in_other_programmes(everywhere, wanted, titles, programme, _closest(mine, wanted.course)):
                return elsewhere
        if unsure:
            # Part of a name can fit several courses. Those of the semester asked about come first, electives last.
            rows = [row for score, row in scored if score >= MIN_COURSE_SCORE]
            rows.sort(key=lambda row: (wanted.semester not in (None, row[0].semester), row[0].semester is None))
    about = ""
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
    if wanted.about == "total_credits" and programme and not wanted.course:
        return await _total_credits(db, rows, titles[programme][regulation], regulation)
    if wanted.topic and wanted.course_type in ("PE", "NPE"):
        # "electives in networking" asks for a printed group of electives.
        parts = [part.strip() for part in re.split(r"\s+and\s+|[,/&]", wanted.topic) if part.strip()]
        named = [row for row in rows if row[0].course_type == wanted.course_type]
        groups = sorted({row[0].elective_group_id for row in named if row[0].elective_group_id})
        fitting: set[str] = set()
        for part in parts:
            close = best(
                groups,
                lambda group, part=part: course_score(
                    _root(part),
                    None,
                    _root(re.sub(r"(?i)\b(?:professional |open |free )?electives?(?: in)?\b", "", group).strip()),
                ),
            )
            fitting |= set(close)
            # A language model may still know what an unrecognised field means.
            unsure = unsure or not close
        if fitting:
            rows = [row for row in named if row[0].elective_group_id in fitting]
            wanted = wanted.model_copy(update={"topic": None})
            about = f" about {listed(parts)}"
        else:
            rows, unsure = named or rows, False
    if letters := _SUBJECT_CODES.get((wanted.topic or "").lower()):
        # The code of a course says which subject it belongs to. "Linear Algebra" never says "maths".
        if of_subject := [row for row in rows if letters in row[0].course_code]:
            rows, about = of_subject, f" of {(wanted.topic or '').lower()}"
            wanted = wanted.model_copy(update={"topic": None})
    if wanted.topic:
        return await _teaching(db, rows, wanted.topic, f"{programme} {regulation}")
    if wanted.course:
        # The reader's own programme first, then the department that the code is named after.
        rows.sort(
            key=lambda row: (
                row[0].department_code != user.department_code,
                row[0].department_code != re.sub(r"[^A-Z]", "", row[0].course_code[:-1]),
            )
        )
        found = await _course_details(db, user, rows, titles, wanted)
        # Part of a name fits many courses: "project" is not Project Management.
        found.unsure = unsure
        return found
    chosen_in = wanted.semester
    if wanted.semester and wanted.course_type in ("PE", "NPE"):
        wanted = wanted.model_copy(update={"semester": None})  # Elective lists belong to no semester.
    if wanted.semester:
        last = max((row[0].semester or 0 for row in rows), default=0)
        rows = [row for row in rows if row[0].semester == wanted.semester]
        if not rows and wanted.semester > last > 0:
            return Found(missing=f"The {programme} {regulation} curriculum ends with semester {last}", final=True)
    if wanted.course_type:
        of_type = [row for row in rows if row[0].course_type == wanted.course_type]
        if len(of_type) == len(rows) and not about:
            wanted = wanted.model_copy(update={"course_type": None})  # Nothing was left out, so nothing needs saying.
        rows = of_type
    if wanted.labs_only:
        rows = [row for row in rows if row[0].practical_hours]
    if not wanted.semester and not wanted.course_type and not wanted.labs_only and not about:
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
    evidence = evidence[:8]
    numbered = [(number, item) for number, (_, items) in enumerate(list(pages.values())[:8], 1) for item in items]
    others: list[dict[str, Any]] = []
    total = None
    if wanted.semester and not wanted.course_type and not wanted.labs_only:
        # Rows of the semester's table without a course code, such as elective slots, and its printed total.
        document = rows[0][1]
        printed = document.metadata_json.get("extraction", {}).get("semesters", {}).get(str(wanted.semester), {})
        others, total = printed.get("others", []), printed.get("total")
        lines = [f"{row['name']}; {row['credits']} credits; no course code, the student chooses" for row in others]
        if total:
            lines.append(f"Total printed for semester {wanted.semester}: {total} credits")
        for source in evidence:
            if lines and source.document_id == document.id and source.page == printed["page"]:
                source.content += "\n" + "\n".join(lines)
                break
        else:
            others, total = [], None
    direct = _say_courses(numbered, f"{programme} {regulation}", wanted, others, total, about)
    if wanted.course_type and chosen_in and not about:
        direct = f"{_elective_slots(rows[0][1], chosen_in, evidence)}\n\n{direct}"
    return Found(evidence, direct=direct, settled=bool(about), unsure=unsure)


_GRAND_TOTAL = re.compile(
    r"^\s*total credits?\b[^\d\n]*(?:\(\s*sem[^)]*\))?\W*(\d{3})\b.*$", re.IGNORECASE | re.MULTILINE
)


async def _total_credits(db: AsyncSession, rows: list[Any], title: str, regulation: str) -> Found:
    """The credits of a whole degree: the grand total a handbook prints, and the total under each semester."""
    document: Document = rows[0][1]
    chunk = CurriculumChunk
    passages = await db.execute(
        select(chunk.page_number, chunk.content)
        .where(chunk.document_id == document.id, chunk.content.ilike("%total credit%"))
        .order_by(chunk.page_number)
    )
    totals = [(page, match) for page, content in passages if (match := _GRAND_TOTAL.search(content))]
    semesters = document.metadata_json.get("extraction", {}).get("semesters", {})
    last = max((row[0].semester or 0 for row in rows), default=0)
    printed = {number: semesters.get(str(number), {}).get("total") for number in range(1, last + 1)}
    whole = bool(printed) and all(printed.values())
    named = f"{title}, {regulation} regulation"
    evidence, lines = [], []
    if totals:
        page, match = totals[0]
        evidence.append(evidence_from(document, page, "Total credits", match[0].strip()))
        lines.append(f"{named}, needs **{match[1]} credits** in total [1].")
    elif not whole:
        return Found(missing=f"The {title} curriculum doesn't print its total credits")
    if whole:
        pages: dict[int, list[int]] = {}
        for number in printed:
            pages.setdefault(semesters[str(number)]["page"], []).append(number)
        table = []
        for page, numbers in pages.items():
            texts = [f"Total printed for semester {number}: {printed[number]} credits" for number in numbers]
            evidence.append(evidence_from(document, page, "Semester totals", "\n".join(texts)))
            table += [f"| {number} | {printed[number]} | [{len(evidence)}] |" for number in numbers]
        if not totals:
            degree = sum(int(total) for total in printed.values())
            evidence[-1].content += f"\nAll semesters together: {degree} credits"
            lines.append(f"The semesters of {named}, add up to **{degree} credits** [{len(evidence)}].")
        lines += ["", "| Semester | Credits | Source |", "|---|---|---|", *table]
    return Found(evidence, direct="\n".join(lines), settled=True)


def _elective_slots(document: Document, semester: int, evidence: list[Evidence]) -> str:
    """How many electives the semester has room for, which is all that a curriculum fixes."""
    printed = document.metadata_json.get("extraction", {}).get("semesters", {}).get(str(semester), {})
    slots = [row for row in printed.get("others", []) if "elective" in row["name"].lower()]
    rest = "The curriculum prints the electives in groups, not by semester, so your department decides which ones run."
    if not slots:
        return f"The curriculum names no elective slot in semester {semester}. {rest}"
    names = [f"{row['name']} ({row['credits']} credits)" for row in slots]
    evidence.append(evidence_from(document, printed["page"], f"Semester {semester}", "\n".join(names)))
    count = "one elective slot" if len(slots) == 1 else f"{len(slots)} elective slots"
    return f"Semester {semester} has {count}: {listed(names)} [{len(evidence)}]. {rest}"


_SUBJECT_CODES = {
    **dict.fromkeys(("math", "maths", "mathematics"), "MAT"),
    "chemistry": "CHY",
    "physics": "PHY",
}


def _hours(course: CurriculumCourse) -> str:
    if course.lecture_hours is None:
        return ""
    return f"{course.lecture_hours}-{course.tutorial_hours}-{course.practical_hours}"


def _credits(course: CurriculumCourse) -> str:
    return f"{course.credits.normalize():f}" if course.credits is not None else ""


def _say_courses(
    rows: list[tuple[int, CurriculumCourse]],
    programme: str,
    wanted: Lookup,
    others: list[dict[str, Any]],
    total: int | None,
    about: str = "",
) -> str:
    kinds = {"PE": "professional electives", "NPE": "open and free electives", "core": "core courses"}
    kind = kinds.get(wanted.course_type or "", "courses") + (" with lab hours" if wanted.labs_only else "")
    where = f"Semester {wanted.semester} of {programme}" if wanted.semester else f"The {programme} curriculum"
    sources = "".join(f"[{number}]" for number in sorted({number for number, _ in rows}))
    heads = ["| Code | Course | L-T-P | Credits |", "|---|---|---|---|"]
    if wanted.course_type in ("PE", "NPE"):
        groups: dict[str, list[tuple[int, CurriculumCourse]]] = {}
        for number, course in rows:
            groups.setdefault(course.elective_group_id or "Others", []).append((number, course))
        said = [f"{where} lists {len(rows)} {kind}{about}, in the groups printed there:"]
        for group, members in groups.items():
            marks = "".join(f"[{number}]" for number in sorted({number for number, _ in members}))
            lines = [f"| {c.course_code} | {c.course_name} | {_hours(c)} | {_credits(c)} |" for _, c in members]
            said += ["", f"**{group}** {marks}", "", *heads, *lines]
        return "\n".join(said)
    table = [*heads, *(f"| {c.course_code} | {c.course_name} | {_hours(c)} | {_credits(c)} |" for _, c in rows)]
    table += [f"| \u2013 | {row['name']} | {row['hours'] or ''} | {row['credits']} |" for row in others]
    worth = f" and **{total} credits**" if total else ""
    # Live-in-Labs is optional, so some programmes leave it out of the total.
    added = sum(c.credits or 0 for _, c in rows) + sum(row["credits"] for row in others)
    optional = [c.course_name for _, c in rows if "LIV" in c.course_code] if total and added > total else []
    said = [f"{where} has {len(rows) + len(others)} {kind}{about}{worth}: {sources}", "", *table]
    if optional:
        said += ["", f"The printed total leaves out {listed(optional)}."]
    return "\n".join(said)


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
    if course.other_load:
        parts.append(f"but page {course.other_load_page} prints L-T-P-C {course.other_load}")
    if course.ltpc_anomaly:
        parts.append("the printed hours and credits do not add up")
    return "; ".join(parts)


# What a question can be about, with the parts of a course description that answer it.
_PARTS = {
    "syllabus": ("unit", "syllabus", "intro"),
    "textbooks": ("textbooks", "references", "books"),
    "objectives": ("objectives",),
    "outcomes": ("outcomes",),
    "evaluation": ("evaluation",),
}
_OPENINGS = {
    "syllabus": "This is the syllabus",
    "textbooks": "These are the books",
    "objectives": "These are the objectives",
    "outcomes": "These are the outcomes",
    "evaluation": "This is the evaluation pattern",
}
_NEW_ITEM = re.compile(r"^\s*(?:\[?\d{1,2}[.)\]]|[^\w\s(\"'\u201c\u2018\[*]|CO\s*-?\s*\d)")


def _items(text: str) -> list[str]:
    """The entries of a printed list, with entries that wrap over several lines joined again."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    marked = bool(lines) and bool(_NEW_ITEM.match(lines[0]))
    items: list[str] = []
    for number, line in enumerate(lines):
        # Without numbers or bullets, a short line or a full stop ends an entry.
        starts = (
            _NEW_ITEM.match(line)
            if marked
            else not number or len(lines[number - 1]) < 75 or lines[number - 1][-1] == "."
        )
        if starts or not items:
            items.append(re.sub(r"^\s*(?:\[?\d{1,2}[.)\]]|[^\w\s(\"'\u201c\u2018\[*])\s*", "", line))
        else:
            items[-1] += f" {line}"
    return [item for item in items if item]


async def course_passages(db: AsyncSession, course_id: UUID) -> list[CurriculumChunk]:
    """The description of one course, in printed order."""
    order = CurriculumChunk.metadata_json["order"].as_integer()
    query = select(CurriculumChunk).where(
        CurriculumChunk.course_id == course_id, CurriculumChunk.chunk_type.in_(("syllabus_unit", "general"))
    )
    return list(await db.scalars(query.order_by(order).options(defer(CurriculumChunk.embedding))))


async def _course_part(
    db: AsyncSession, user: CurrentUser, rows: list[Any], titles: dict[str, dict[str, str]], wanted: Lookup
) -> Found:
    """The textbooks, units or another part of one course, as printed."""
    about = wanted.about or "syllabus"
    for item, document in rows:
        chunks = [chunk for chunk in await course_passages(db, item.id) if chunk.metadata_json["part"] in _PARTS[about]]
        if wanted.unit:
            chunks = [chunk for chunk in chunks if chunk.metadata_json.get("unit_number") == wanted.unit]
        if not chunks:
            continue
        pages: dict[int, list[str]] = {}
        for chunk in chunks:
            pages.setdefault(chunk.page_number, []).append(chunk.content)
        numbers = {page: number for number, page in enumerate(pages, 1)}
        evidence = [
            evidence_from(document, page, f"{item.course_code} {item.course_name}", "\n\n".join(texts))
            for page, texts in pages.items()
        ]
        opening = f"This is unit {wanted.unit}" if wanted.unit else _OPENINGS[about]
        said = [
            f"{opening} of {item.course_name} ({item.course_code}) in "
            f"{titles[item.department_code][item.regulation_year]}, {item.regulation_year} regulation:"
        ]
        heading = ""
        for chunk in chunks:
            _, title, body = [*chunk.content.split("\n", 2), "", ""][:3]
            mark = f"[{numbers[chunk.page_number]}]"
            if title != heading:
                said.append(f"**{title}** {mark}")
                heading = title
            elif body:
                said[-1] += mark if mark not in said[-1] else ""
            if about == "syllabus" and body:
                said.append(" ".join(body.split()))
            elif about == "evaluation" and body:
                said.append("  \n".join(line.strip() for line in body.splitlines()))
            elif body:
                said.append("\n".join(f"- {entry}" for entry in _items(body)))
        return Found(evidence[:8], direct="\n\n".join(said))
    item, _ = rows[0]
    part = f"unit {wanted.unit}" if wanted.unit else about
    return Found(
        missing=f"I couldn't find {part} for {item.course_name} ({item.course_code}) in the curriculum", final=True
    )


async def _teaching(db: AsyncSession, rows: list[Any], topic: str, programme: str) -> Found:
    """The courses of one curriculum whose printed description names a topic."""
    known = {row[0].id: row for row in rows}
    chunk = CurriculumChunk
    query = select(chunk).where(chunk.course_id.in_(known), chunk.metadata_json["part"].as_string().is_not(None))
    query = query.where(chunk.metadata_json["part"].as_string().in_(("unit", "syllabus", "objectives", "outcomes")))
    query = query.order_by(chunk.metadata_json["order"].as_integer()).options(defer(chunk.embedding))
    found = list(await db.scalars(query.where(chunk.search.op("@@")(func.phraseto_tsquery("english", topic)))))
    by_course: dict[UUID, CurriculumChunk] = {}
    for passage in found:
        if passage.course_id is None:
            continue
        kept = by_course.get(passage.course_id)
        # The unit that teaches it says more than an outcome that mentions it.
        if kept is None or ("unit_number" in passage.metadata_json and "unit_number" not in kept.metadata_json):
            by_course[passage.course_id] = passage
    if not by_course:
        return Found(missing=f"No course description in the {programme} curriculum names {topic}")
    ordered = sorted(by_course, key=lambda key: known[key][0].semester or 99)[:8]
    evidence, lines = [], []
    for number, key in enumerate(ordered, 1):
        (item, document), passage = known[key], by_course[key]
        unit = passage.metadata_json.get("unit_number")
        where = [f"unit {unit}"] if unit else []
        where.append(f"semester {item.semester}" if item.semester else "elective")
        content = f"{passage.content}\n{_course_line(item)}"
        evidence.append(evidence_from(document, passage.page_number, f"{item.course_code} {item.course_name}", content))
        lines.append(f"- **{item.course_name}** ({item.course_code}), {', '.join(where)} [{number}]")
    said = f"In the {programme} curriculum, {topic} comes up in:"
    more = f"\n\n{len(by_course) - 8} more courses mention it." if len(by_course) > 8 else ""
    return Found(evidence, direct=f"{said}\n\n" + "\n".join(lines) + more, settled=True)


def _in_other_programmes(
    rows: list[tuple[CurriculumCourse, Document]],
    wanted: Lookup,
    titles: dict[str, dict[str, str]],
    own: str,
    closest: tuple[CurriculumCourse, Document] | None,
) -> Found | None:
    """For a course that the reader's own curriculum doesn't have: the newest entry of each programme that does."""
    newest: dict[str, tuple[CurriculumCourse, Document]] = {}
    for item, document in rows:  # Newest regulation first.
        if course_score(wanted.course or "", None, item.course_name) >= SURE_COURSE_SCORE:
            newest.setdefault(item.department_code, (item, document))
    if not newest:
        return None
    # B.Tech programmes have short codes. The others carry their degree in front.
    chosen = sorted(newest.values(), key=lambda row: ("-" in row[0].department_code, row[0].department_code))[:5]
    chosen = [closest, *chosen] if closest else chosen
    evidence, lines = [], []
    for number, (item, document) in enumerate(chosen, 1):
        needs = item.prerequisites_raw
        text = _course_line(item) + (f"\nPrerequisites: {needs}" if needs else "")
        evidence.append(evidence_from(document, item.source_page or 1, "Course list", text))
        said = "no prerequisites" if needs == NONE_STATED else f"needs {needs.rstrip('.')}" if needs else ""
        if wanted.about == "prerequisites" and not needs:
            said = "no prerequisites are stated"
        programme = titles[item.department_code][item.regulation_year]
        parts = [f"{item.course_name} ({item.course_code})", f"{programme}, {item.regulation_year} regulation", said]
        lines.append(f"- {'; '.join(filter(None, parts))} [{number}]")
    more = f"\n\n{len(newest) - 5} more programmes have it." if len(newest) > 5 else ""
    said = f"I found no course called {wanted.course} in the {own} curriculum."
    if closest:
        said += f" The closest one there is:\n\n{lines.pop(0)}"
    said += "\n\nThese programmes have it:\n\n" + "\n".join(lines) + more
    said += "\n\nYour department can tell you whether you may take it from another programme."
    return Found(evidence, direct=said, settled=True)


def _root(text: str) -> str:
    """ "Networking" is "Networks"."""
    return re.sub(r"(?i)(?<=\w{4})(?:ing|s)\b", "", text)


def _closest(rows: list[tuple[CurriculumCourse, Document]], wanted: str) -> tuple[CurriculumCourse, Document] | None:
    """ "Blockchain Technology" is "Block Chain and its Applications" elsewhere: the main word decides."""
    main = re.match(r"\W*(?:introduction to |the )?(\w+)", wanted.lower())
    if not main or len(main[1]) < 7:
        return None
    return next((row for row in rows if re.sub(r"\W", "", row[0].course_name.lower()).startswith(main[1])), None)


# So that a missing entry is not taken for a permission.
NOT_STATED = "Prerequisites: the document states none, and it does not say whether other courses are expected first"


async def _course_details(
    db: AsyncSession, user: CurrentUser, rows: list[Any], titles: dict[str, dict[str, str]], wanted: Lookup
) -> Found:
    about = wanted.about
    if wanted.unit or about in _PARTS:
        return await _course_part(db, user, rows, titles, wanted)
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
        none_needed = stated == NONE_STATED
        text = about_course if stated else f"{about_course}\n{NOT_STATED}"
        evidence.append(evidence_from(document, item.source_page or 1, "Course list", text))
        mark = f"[{len(evidence)}]"
        if stated:
            text = f"{about_course}\nPrerequisites: {stated}"
            page = item.prerequisites_page or item.source_page or 1
            evidence.append(evidence_from(document, page, f"{item.course_code} prerequisites", text))
        name = f"{item.course_name} ({item.course_code})"
        of = "" if item.department_code == user.department_code else f" of {programme}"
        if about == "prerequisites":
            if none_needed:
                said.append(f"{name} has no prerequisites [{len(evidence)}].")
            elif stated:
                said.append(f"{name} needs: {stated.rstrip('.')} [{len(evidence)}].")
            else:
                said.append(
                    f"The curriculum doesn't state any prerequisites for {name} {mark}. "
                    "That isn't a confirmation that none are expected, so check with your department."
                )
        elif about is None and item.credits is not None:
            hours = f" (L-T-P {_hours(item)})" if _hours(item) else ""
            if item.practical_hours:
                hours = f" (L-T-P {_hours(item)}, so {item.practical_hours} practical hours a week)"
            when = f" and is in semester {item.semester}" if item.semester else ""
            if not when and item.elective_group_id:
                when = f" and is listed under {item.elective_group_id}"
            amount = f"**{_credits(item)} credit{'' if item.credits == 1 else 's'}**"
            said.append(f"{name} has {amount}{hours}{when}, in the {item.regulation_year} regulation{of} {mark}.")
            if item.other_load and item.other_load_page:
                text = f"{about_course}\nPage {item.other_load_page} prints L-T-P-C {item.other_load}"
                evidence.append(evidence_from(document, item.other_load_page, f"{item.course_code} heading", text))
                said[-1] += (
                    f" But the same document prints L-T-P-C {item.other_load} on page {item.other_load_page} "
                    f"[{len(evidence)}], so confirm it with your department."
                )
        by_page: dict[int, list[str]] = {}
        for chunk in await course_passages(db, item.id):
            by_page.setdefault(chunk.page_number, []).append(chunk.content)
        evidence += [
            evidence_from(document, page, f"{item.course_code} syllabus", "\n".join(contents))
            for page, contents in by_page.items()
        ]
    return Found(evidence[:8], direct="\n\n".join(said) or None)


def evidence_from(document: Document, page: int, section: str, content: str) -> Evidence:
    return Evidence(document.id, document.title or document.filename, page, section, content, document.source_url)
