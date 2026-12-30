"""What the past papers of a course look like: which there are, how they are built and what each unit carries."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import Document, PyqPaper, PyqQuestion
from app.schemas.auth import CurrentUser
from app.services import pyq_service
from app.services.lookup_service import Found, evidence_from, listed
from app.services.pyq_service import EXAM_NAMES, Row, branches_of, name_of
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

MOST_PAPERS = 12
WHOLE_PAPER = 40
# A sum that is none of these comes from marks that the scan has lost.
_FULL_MARKS = {20, 25, 30, 40, 50, 60, 70, 75, 80, 100}


@dataclass
class Asked:
    """Which papers of a course are meant."""

    course: str
    exam_type: str | None = None
    year_from: int | None = None
    year_to: int | None = None


@dataclass
class _Paper:
    paper: PyqPaper
    document: Document
    rows: list[Row] = field(default_factory=list)

    @property
    def exam(self) -> str:
        return f"{EXAM_NAMES.get(self.paper.exam_type, 'Exam')} {self.paper.academic_year}"

    @property
    def branches(self) -> str:
        return ", ".join(branches_of(self.paper)) or "not stated"


async def _papers(db: AsyncSession, user: CurrentUser, asked: Asked) -> list[_Paper]:
    """The papers of one course with their questions: those of the reader's branch first, then the newest."""
    query = (
        select(PyqQuestion, PyqPaper, Document)
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(reader_scope(user), func.lower(PyqPaper.subject_name) == asked.course.lower())
        .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
        .order_by(PyqPaper.academic_year.desc(), PyqPaper.id, PyqQuestion.position)
    )
    if asked.exam_type:
        query = query.where(PyqPaper.exam_type == asked.exam_type)
    if asked.year_from:
        query = query.where(PyqPaper.academic_year >= asked.year_from)
    if asked.year_to:
        query = query.where(PyqPaper.academic_year <= asked.year_to)
    found: dict[UUID, _Paper] = {}
    for row in await db.execute(query):
        found.setdefault(row[1].id, _Paper(row[1], row[2])).rows.append(row._tuple())
    return sorted(found.values(), key=lambda one: user.department_code not in branches_of(one.paper))


def _own(papers: Sequence[_Paper], user: CurrentUser) -> list[_Paper]:
    """Those of the reader's branch, or all of them when there are none."""
    own = [one for one in papers if user.department_code in branches_of(one.paper)]
    return own or list(papers)


def _span(papers: Iterable[_Paper]) -> str:
    years = sorted({one.paper.academic_year for one in papers})
    return str(years[0]) if len(years) == 1 else f"{years[0]} to {years[-1]}"


def _source(one: _Paper, more: str = "") -> Evidence:
    text = f"{name_of(one.paper)}\n{more}".strip()
    return evidence_from(one.document, 1, "Question paper", text)


def _kind(asked: Asked) -> str:
    return f"{EXAM_NAMES[asked.exam_type].lower()} " if asked.exam_type else ""


def _counted(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"


async def overview(db: AsyncSession, user: CurrentUser, asked: Asked) -> Found | None:
    """ "How many os papers do you have": the papers of one course."""
    papers = await _papers(db, user, asked)
    if not papers:
        return None
    shown = papers[:MOST_PAPERS]
    evidence, lines = [], ["| Year | Exam | Branch | Questions |", "|---|---|---|---|"]
    for number, one in enumerate(shown, 1):
        evidence.append(_source(one, _counted(len(one.rows), "question")))
        exam = EXAM_NAMES.get(one.paper.exam_type, "Exam")
        lines.append(f"| {one.paper.academic_year} | {exam} [{number}] | {one.branches} | {len(one.rows)} |")
    said = f"I have **{_counted(len(papers), f'{_kind(asked)}paper')}** of {asked.course}, {_span(papers)}:"
    if len(papers) > len(shown):
        lines += ["", f"These are {len(shown)} of them. The Question papers page has them all."]
    choices = [f"Latest {asked.course} paper", f"Important topics for {asked.course}"]
    return Found(evidence, "\n".join([said, "", *lines]), settled=True, computed=True, choices=choices)


async def newest(db: AsyncSession, user: CurrentUser, asked: Asked) -> Found | None:
    """ "Latest os paper": one whole paper in words, rather one of the reader's branch."""
    papers = _own(await _papers(db, user, asked), user)
    if not papers:
        return None
    one = papers[0]
    rows = one.rows[:WHOLE_PAPER]
    evidence, lines = pyq_service.printed(rows)
    said = f"The newest {_kind(asked)}paper of {asked.course} I have is the {one.exam[0].lower()}{one.exam[1:]} exam"
    said += f" of {one.branches} [1]:" if branches_of(one.paper) else " [1]:"
    return Found(
        evidence,
        f"{said}\n\n" + "\n".join(lines) + pyq_service.care(rows),
        settled=True,
        computed=True,
        questions=[str(row[0].id) for row in rows],
        choices=["Answer question 1", f"Important topics for {asked.course}"],
    )


async def pattern(db: AsyncSession, user: CurrentUser, asked: Asked) -> Found | None:
    """ "Os question paper pattern": how the newest papers were built."""
    papers = _own(await _papers(db, user, asked), user)
    kinds: dict[str, _Paper] = {}
    for one in papers:
        if one.paper.exam_type != "lab_evaluation":
            kinds.setdefault(one.paper.exam_type, one)
    if not kinds:
        return None
    evidence, lines = [], ["| Paper | Questions | Marks for one part | Total |", "|---|---|---|---|"]
    for number, one in enumerate(kinds.values(), 1):
        mains = {re.sub(r"\D.*", "", row[0].question_number) or row[0].question_number for row in one.rows}
        marks = [row[0].marks for row in one.rows if row[0].marks]
        each = f"{min(marks)} to {max(marks)}" if marks and min(marks) < max(marks) else str(next(iter(marks), "?"))
        parts = f" with {len(one.rows)} parts" if len(one.rows) > len(mains) else ""
        total = str(sum(marks)) if len(marks) == len(one.rows) and sum(marks) in _FULL_MARKS else "not certain"
        built = f"{len(mains)}{parts}"
        evidence.append(_source(one, f"Questions: {built}; marks: {each}; total: {total}"))
        lines.append(f"| {one.exam} [{number}] | {built} | {each} | {total} |")
    said = f"No document prints a pattern for {asked.course}. This is how the newest papers were built:"
    after = "The next paper can be built in another way."
    choices = [f"Latest {asked.course} paper", f"Important topics for {asked.course}"]
    return Found(evidence, "\n".join([said, "", *lines, "", after]), settled=True, computed=True, choices=choices)


async def units(db: AsyncSession, user: CurrentUser, asked: Asked, portion: bool = False) -> Found | None:
    """What each unit carried in the papers: for "which unit is important", and for the portion of an exam."""
    papers = _own([one for one in await _papers(db, user, asked) if _tagged(one)], user)
    if not papers:
        return None
    by_unit: dict[int, list[Row]] = {}
    for one in papers:
        for row in one.rows:
            if row[0].unit_number:
                by_unit.setdefault(row[0].unit_number, []).append(row)
    shown = papers[:MOST_PAPERS]
    marks_in_all = sum(row[0].marks or 0 for rows in by_unit.values() for row in rows) or 1
    table = ["| Unit | Questions | Share of the marks | Asked most |", "|---|---|---|---|"]
    for unit, rows in sorted(by_unit.items()):
        share = round(100 * sum(row[0].marks or 0 for row in rows) / marks_in_all)
        topics = Counter(row[0].topic_tag for row in rows if row[0].topic_tag)
        table.append(f"| {unit} | {len(rows)} | {share} % | {', '.join(name for name, _ in topics.most_common(3))} |")
    marks = "".join(f"[{number}]" for number in range(1, len(shown) + 1))
    count = _counted(len(papers), f"{_kind(asked)}paper")
    said = f"In the {count} of {asked.course} I have ({_span(papers)}), the units came up like this: {marks}"
    if portion:
        exam = "the exam" if not asked.exam_type else f"the {EXAM_NAMES[asked.exam_type].lower()} exam"
        said = f"The curriculum doesn't say which units {exam} covers. {said}"
    after = "This shows what came before, not what will come."
    kind = "end sem" if asked.exam_type == "end_semester" else "mid sem"
    choices = [f"Important topics for {asked.course}", f"Syllabus of {asked.course}"]
    choices += [] if asked.exam_type else [f"{asked.course} {kind} papers"]
    evidence = [_source(one) for one in shown]
    return Found(evidence, "\n".join([said, "", *table, "", after]), settled=True, computed=True, choices=choices)


def _tagged(one: _Paper) -> bool:
    return any(row[0].unit_number for row in one.rows)


async def within(db: AsyncSession, user: CurrentUser, text: str) -> tuple[str | None, str]:
    """The course after an "in", and the text without it: "asked more in os, deadlock or paging"."""
    for found in re.finditer(r"\b(?:in|for|from|of) (?:the )?(?=[a-z0-9])", text):
        words = text[found.end() :].split()
        for length in range(min(7, len(words)), 0, -1):
            wanted = " ".join(words[:length]).strip("?.,")
            if name := await pyq_service.course_named(db, user, wanted):
                return name, f"{text[: found.start()].strip()} , {' '.join(words[length:])}".strip()
    return None, text


def _cut(question: str) -> str:
    text = " ".join(question.split())
    return text if len(text) <= 220 else f"{text[:220].rsplit(' ', 1)[0]} ..."


_COMES = (
    r"(?:(?:been|being|was|is|were|are|got|get|gets) )?"
    r"(?:asked|ask|come|comes|came|repeated|repeat|appeared|appears?)(?: up)?"
)
_BE = r"(?:was|is|were|are|has|have|did|does|do|will)"
_OFTEN = (
    re.compile(
        rf"(?:how (?:many times|often|frequently|much)|(?:no\.?|number) of times) (?:{_BE} )?(?P<topic>.+?) {_COMES}\b"
        r"(?P<rest>.*)"
    ),
    re.compile(rf"{_BE} (?P<topic>.+?) {_COMES}\b(?P<rest>.*)"),
    re.compile(
        rf"how many (?:questions?|qns?|pyqs?)(?: (?:are|were|was|is|have) (?:there|been))?(?: {_COMES})?"
        r" (?:from|on|about|of) (?P<topic>[^,]+)(?P<rest>.*)"
    ),
    re.compile(
        r"(?:is|are) (?P<topic>.+?) (?:an? )?(?:very |really )?(?:important|imp|repeated|frequent)"
        r"(?: (?:topic|question|chapter|part))?\b(?P<rest>.*)"
    ),
)
_OFTEN_FILLER = set(
    """a again all always an and any asked at been before every exam exams far for frequently from generally in is it
    last lot many mostly much never now of often or our paper papers past previous pyq pyqs question questions regularly
    so sometimes the there till times usually year years end mid sem semester term important old""".split()
)


async def how_often(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    """ "How many times was deadlock asked in os": counted in the papers there are."""
    text = " ".join(re.sub(r"[?!]", " ", message.lower()).split()).strip(" .")
    if len(text.split()) > 16 or not any(pattern.fullmatch(text) for pattern in _OFTEN):
        return None
    course, said = await within(db, user, text)
    said = " ".join(said.replace(" ,", " ").split())
    found = next((match for pattern in _OFTEN if (match := pattern.fullmatch(said))), None)
    if found is None or set(re.findall(r"[a-z0-9]+", found["rest"])) - _OFTEN_FILLER:
        return None
    topic = re.sub(r"^(?:the|a|an|any|there|questions? (?:from|on|about)) ", "", found["topic"].strip())
    if (found.re is _OFTEN[-1] and course is None) or len(topic.split()) > 5 or set(topic.split()) <= _OFTEN_FILLER:
        return None
    rows = await pyq_service.tally(db, user, topic, course)
    if not rows and course is None:
        return None
    course = course or rows[0][1].subject_name
    papers = await _papers(db, user, Asked(course))
    if not papers:
        return None
    if not rows:
        source = _source(papers[0], f"{_counted(len(papers), 'paper')} of {course}")
        count = _counted(len(papers), "paper")
        nothing = f"None of the {count} of {course} I have ({_span(papers)}) names **{topic}**. [1]"
        return Found([source], nothing, settled=True, computed=True, choices=[f"Important topics for {course}"])
    having = {row[1].id for row in rows}
    held = [one for one in papers if one.paper.id in having]
    evidence, listed_rows = [], []
    for row in rows[:3]:
        printed = f"{name_of(row[1])}\n{row[0].question_text}"
        evidence.append(evidence_from(row[2], row[0].page_number, "Question paper", printed))
        worth = f", {row[0].marks} marks" if row[0].marks else ""
        when = f"{EXAM_NAMES[row[1].exam_type].lower()} {row[1].academic_year}{worth}"
        listed_rows.append(f"- {_cut(row[0].question_text)} ({when}) [{len(evidence)}]")
    title = f"{topic[0].upper()}{topic[1:]}"
    marks = "".join(f"[{number}]" for number in range(1, len(evidence) + 1))
    opening = (
        f"**{title}** came up in **{_counted(len(rows), 'question')}** of {course}, in {len(held)} of the"
        f" {_counted(len(papers), 'paper')} I have ({_span(papers)}). {marks}"
    )
    table = ["| Exam | Papers that asked it | Papers there are |", "|---|---|---|"]
    for kind, name in EXAM_NAMES.items():
        if every := [one for one in papers if one.paper.exam_type == kind]:
            asked = sum(one.paper.id in having for one in every)
            table.append(f"| {name} | {asked} | {len(every)} |")
    note = "This shows what came before, not what will come."
    lines = [opening, "", *table, "", "The newest questions on it:", "", *listed_rows, "", note]
    choices = [f"Questions on {topic} in {course}", f"Teach me {topic}", f"Important topics for {course}"]
    return Found(evidence, "\n".join(lines), settled=True, computed=True, choices=choices)


async def of_courses(db: AsyncSession, user: CurrentUser, names: Sequence[str], whose: str) -> Found | None:
    """ "Question papers of sem 3": how many there are for each of these courses."""
    wanted = {name.lower(): name for name in names}
    rows = await db.execute(
        select(PyqPaper, Document)
        .join(Document, Document.id == PyqPaper.document_id)
        .where(reader_scope(user), func.lower(PyqPaper.subject_name).in_(wanted))
        .order_by(PyqPaper.academic_year.desc(), PyqPaper.id)
    )
    found: dict[str, list[_Paper]] = {}
    for paper, document in rows:
        found.setdefault(paper.subject_name.lower(), []).append(_Paper(paper, document))
    if not found:
        return None
    evidence, lines = [], ["| Course | Papers | Years |", "|---|---|---|"]
    for key, name in wanted.items():
        if papers := found.get(key):
            evidence.append(_source(papers[0], f"{name}: {_counted(len(papers), 'paper')}, {_span(papers)}"))
            lines.append(f"| {name} | {len(papers)} [{len(evidence)}] | {_span(papers)} |")
    without = [name for key, name in wanted.items() if key not in found]
    said = [f"These are the past papers I have for {whose}:", "", *lines]
    if without:
        said += ["", f"There are none of {listed(without, 'or')}."]
    choices = [f"Previous year questions of {wanted[key]}" for key in wanted if key in found]
    return Found(evidence, "\n".join(said), settled=True, computed=True, choices=choices[:5])
