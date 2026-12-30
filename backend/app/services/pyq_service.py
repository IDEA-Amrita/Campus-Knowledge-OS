"""Question papers: storing them, finding questions across branches and years, and what is asked most."""

import re
from collections.abc import Sequence
from difflib import get_close_matches
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Text, and_, case, cast, func, insert, literal, or_, select, text, true
from sqlalchemy.dialects.postgresql import ARRAY, array
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.ai.embeddings import get_embeddings
from app.core.exceptions import AppError
from app.models import CurriculumChunk, CurriculumCourse, Document, PyqPaper, PyqQuestion
from app.processing.pyq.header import readable
from app.processing.pyq.topic_tagger import Unit, tag
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.schemas.pyq import (
    PaperChoices,
    PaperItem,
    PaperSearch,
    QuestionDetail,
    QuestionItem,
    QuestionRegion,
    SubjectChoice,
    TopicCount,
)
from app.services.lookup_service import Found, evidence_from
from app.services.programmes import ALIASES, course_score, match_programme
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

MISSING = AppError(404, "NOT_FOUND", "That question doesn't exist or isn't for your account")
EXAM_NAMES = {
    "mid_semester": "Mid semester",
    "end_semester": "End semester",
    "lab_evaluation": "Lab evaluation",
    "supplementary": "Supplementary",
    "model": "Model paper",
    "other": "Exam",
}
CANDIDATES = 60
# Measured with the real model: relevant passages score 0.67 and up, unrelated ones 0.62 and down.
CLOSE = 0.65
SAME_COURSE = 0.85
MOST_COURSES = 25
OWN_BRANCH_YEARS = 2  # In a reply. More of them are a table nobody reads.
IN_CHAT = 8
EACH_UNIT = 3
NEWEST = 3  # Papers cited for a topic.
MIN_NAME_SIMILARITY = 0.6
MISPRINTED_NAME = 0.35  # Enough when the code is the same.


CHECK_FORMULAS = (
    "Fractions and other formulas can come out wrong in this text. Open the source to see the question as printed."
)


def has_formulas(text: str) -> bool:
    # The last ranges are symbols of a font of their own, which nobody else can read.
    return re.search(r"[\U0001d400-\U0001d7ff\u2211\u222b^\ue000-\uf8ff\ufffd]", text) is not None


# "In the interval ." has lost its formula, which was a picture or drawn with shapes.
_GAP = re.compile(
    r"\b(?:interval|functions?|matri(?:x|ces)|equations?|integral|expression|signal|by|from|of|is) [.,;](?=\s|$)"
)


def is_doubtful(text: str) -> bool:
    """Whether the reader should look at the printed question too."""
    return has_formulas(text) or _GAP.search(text) is not None


def name_of(paper: PyqPaper) -> str:
    code = f"{paper.subject_code} " if paper.subject_code and paper.subject_code != paper.subject_name else ""
    return f"{code}{paper.subject_name}, {EXAM_NAMES[paper.exam_type].lower()} {paper.academic_year}"


def number_of(question: PyqQuestion) -> str:
    return f"{question.question_number}{question.sub_question or ''}"


# --- Storing ---


def _plain(name: str) -> list[str]:
    """ "Database Management System" and "DATABASE MANAGEMENT SYSTEMS" are one course."""
    words = re.findall(r"[a-z0-9]+", name.lower().replace("&", " and "))
    return [word.removesuffix("s") for word in words]


async def _units(db: AsyncSession, paper: dict[str, Any]) -> tuple[list[Unit], str | None, str]:
    """The units of the course the paper belongs to, from the newest curriculum that describes it."""
    course, chunk = CurriculumCourse, CurriculumChunk
    described = (
        select(chunk.id)
        .where(
            chunk.course_id == course.id,
            chunk.chunk_type == "syllabus_unit",
            chunk.metadata_json["unit_number"].is_not(None),
        )
        .exists()
    )
    likeness = func.similarity(course.course_name, paper["subject_name"])
    # The name has to agree as well: old codes are gone from the curricula, and some now belong to another course.
    named = paper["subject_name"] != paper["subject_code"]
    same_code = course.course_code == paper["subject_code"]
    # Papers misprint names: "Object Oriented System" for the code of Object Oriented Programming.
    close = or_(likeness >= MIN_NAME_SIMILARITY, and_(same_code, likeness >= MISPRINTED_NAME))
    query = select(course).where(described, close if named else true())
    found = await db.scalar(
        query.where(true() if named else same_code)
        .order_by(same_code.desc().nulls_last(), likeness.desc(), course.regulation_year.desc(), course.department_code)
        .limit(1)
    )
    if found is None:
        return [], None, paper["subject_name"]
    rows = await db.scalars(
        select(chunk).where(
            chunk.course_id == found.id,
            chunk.chunk_type == "syllabus_unit",
            chunk.metadata_json["unit_number"].is_not(None),
        )
    )
    units = []
    for row in rows:
        _, heading, *body = row.content.split("\n")
        text = "\n".join([heading.partition(": ")[2], *body])
        units.append(Unit(int(row.metadata_json["unit_number"]), text, [float(x) for x in row.embedding]))
    # All papers of a course are found under one name, however each of them prints it.
    same = found.course_code == paper["subject_code"] or _plain(found.course_name) == _plain(paper["subject_name"])
    name = readable(found.course_name if same else paper["subject_name"])
    return units, f"{found.course_code} {found.course_name}, {found.regulation_year} regulation", name


async def store(
    db: AsyncSession,
    document: Document,
    facts: dict[str, Any],
    questions: list[dict[str, Any]],
    vectors: list[list[float]],
) -> dict[str, Any]:
    """Saves the paper and returns what to add to its report."""
    units, units_from, name = await _units(db, facts)
    paper = PyqPaper(document_id=document.id, **{**facts, "subject_name": name})
    db.add(paper)
    await db.flush()
    rows = []
    for position, (question, vector) in enumerate(zip(questions, vectors, strict=True)):
        unit, topic = tag(question["question_text"], vector, units)
        rows.append(
            {
                **question,
                "document_id": document.id,
                "paper_id": paper.id,
                "position": position,
                "unit_number": unit,
                "topic_tag": topic,
                "embedding": vector,
            }
        )
    await db.execute(insert(PyqQuestion), rows)
    return {"units_from": units_from, "title": name_of(paper)}


# --- Finding ---


def branches_of(paper: PyqPaper) -> list[str]:
    return [code for code in (paper.branch or "").split(",") if code]


def _of_branches(branches: Sequence[str]) -> ColumnElement[bool]:
    wanted = array([code.strip().upper() for code in branches])
    listed = func.string_to_array(func.coalesce(PyqPaper.branch, ""), ",", type_=ARRAY(Text))
    return listed.op("&&")(cast(wanted, ARRAY(Text)))


async def _subjects(db: AsyncSession, user: CurrentUser) -> list[tuple[str | None, str, int]]:
    rows = await db.execute(
        select(PyqPaper.subject_code, PyqPaper.subject_name, func.count())
        .join(Document, Document.id == PyqPaper.document_id)
        .where(reader_scope(user))
        .group_by(PyqPaper.subject_code, PyqPaper.subject_name)
        .order_by(PyqPaper.subject_name, PyqPaper.subject_code)
    )
    return [(code, name, count) for code, name, count in rows]


def _course(wanted: str, subjects: list[tuple[str | None, str, int]]) -> str | None:
    """The name of the course that was meant. A course keeps its name when its code changes with the regulation."""
    plain = wanted.strip().lower()
    for code, name, _ in subjects:
        if plain in (name.lower(), (code or "").lower()):
            return name
    best = max(subjects, key=lambda item: course_score(wanted, item[0], item[1]), default=None)
    return best[1] if best and course_score(wanted, best[0], best[1]) >= SAME_COURSE else None


def _split_course(query: str, subjects: list[tuple[str | None, str, int]]) -> tuple[str, str | None]:
    """ "deadlocks in dbms" asks for a topic within one course."""
    plain = query.strip(" ?.!")
    if name := _course(plain, subjects):
        return "", name
    for found in re.finditer(r"\s+(?:in|from|of|for)\s+", plain):
        if name := _course(plain[found.end() :], subjects):
            return plain[: found.start()], name
    first, _, rest = plain.partition(" ")
    if rest and (name := _course(first, subjects)):
        return rest, name
    return query, None


def _facets(asked: PaperSearch, course: str | None) -> list[ColumnElement[bool]]:
    rules = [
        course and func.lower(PyqPaper.subject_name) == course.lower(),
        asked.branches and _of_branches(asked.branches),
        asked.year_from and PyqPaper.academic_year >= asked.year_from,
        asked.year_to and PyqPaper.academic_year <= asked.year_to,
        asked.exam_type and PyqPaper.exam_type == asked.exam_type,
        asked.unit_number and PyqQuestion.unit_number == asked.unit_number,
        asked.marks_min and PyqQuestion.marks >= asked.marks_min,
        asked.marks_max and PyqQuestion.marks <= asked.marks_max,
    ]
    return [rule for rule in rules if rule is not None and not isinstance(rule, (str, int, list))]


def _item(question: PyqQuestion, paper: PyqPaper) -> QuestionItem:
    return QuestionItem(
        id=question.id,
        paper_id=paper.id,
        document_id=paper.document_id,
        number=number_of(question),
        text=question.question_text,
        marks=question.marks,
        is_or_alternative=question.is_or_alternative,
        has_diagram=question.has_diagram,
        scanned=question.ocr_confidence is not None,
        check_original=is_doubtful(question.question_text),
        topic=question.topic_tag,
        unit_number=question.unit_number,
        page_number=question.page_number,
        bbox=QuestionRegion.model_validate(question.bbox) if question.bbox else None,
        subject_code=paper.subject_code,
        subject_name=paper.subject_name,
        branches=branches_of(paper),
        academic_year=paper.academic_year,
        exam_type=paper.exam_type,
    )


Row = tuple[PyqQuestion, PyqPaper, Document]


def item(row: Row) -> QuestionItem:
    return _item(row[0], row[1])


async def of_paper(db: AsyncSession, user: CurrentUser, paper_id: UUID) -> list[Row]:
    """All questions of one paper in printed order."""
    rows = await db.execute(
        select(PyqQuestion, PyqPaper, Document)
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(reader_scope(user), PyqPaper.id == paper_id)
        .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
        .order_by(PyqQuestion.position)
    )
    return [row._tuple() for row in rows]


_CODE = re.compile(r"\b(?:\d{2})?[A-Z]{3}\d{3}\b")


async def _find(
    db: AsyncSession, user: CurrentUser, asked: PaperSearch
) -> tuple[list[Row], int, str | None, list[TopicCount]]:
    subjects = await _subjects(db, user)
    query, course = asked.query.strip(), None
    if asked.subject:
        course = _course(asked.subject, subjects)
        if course is None:
            return [], 0, None, []
    elif query:
        query, course = _split_course(query, subjects)
    rules = [reader_scope(user), *_facets(asked, course)]
    base = (
        select(PyqQuestion, PyqPaper, Document)
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(*rules)
        .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
    )
    if query:
        rows = await _ranked(db, base, query, course)
        total, rows = len(rows), rows[asked.offset : asked.offset + asked.limit]
    else:
        total = (
            await db.scalar(select(func.count()).select_from(base.with_only_columns(PyqQuestion.id).subquery())) or 0
        )
        order: list[Any] = [PyqPaper.academic_year.desc(), PyqPaper.subject_name, PyqPaper.id, PyqQuestion.position]
        # A course keeps its name under several codes. When one was named, its papers come first.
        if named := _CODE.search((asked.subject or asked.query).upper()):
            order.insert(0, PyqPaper.subject_code.is_distinct_from(named[0]))
        rows = [row._tuple() for row in await db.execute(base.order_by(*order).limit(asked.limit).offset(asked.offset))]
    return rows, total, course, await _topics(db, rules) if course else []


async def on_topic(db: AsyncSession, user: CurrentUser, course: str, names: Sequence[str], limit: int) -> list[Row]:
    """The questions of one course that are closest to a topic. The names of the topic count in their order."""
    found: dict[UUID, Row] = {}
    for name in names:
        asked = PaperSearch(query=name[:300], subject=course[:255], limit=limit)
        for row in (await _find(db, user, asked))[0]:
            found.setdefault(row[0].id, row)
        if len(found) >= limit:
            break
    # Questions that name the topic come before those that only sound alike.
    named = [row for row in found.values() if any(_says(row[0].question_text, name) for name in names)]
    others = [row for row in found.values() if all(row is not other for other in named)]
    return (named + others)[:limit]


async def of_unit(db: AsyncSession, user: CurrentUser, course: str, unit: int, limit: int) -> list[Row]:
    return (await _find(db, user, PaperSearch(subject=course[:255], unit_number=unit, limit=limit)))[0]


async def course_named(db: AsyncSession, user: CurrentUser, name: str) -> str | None:
    return _course(name, await _subjects(db, user))


async def is_course(db: AsyncSession, user: CurrentUser, name: str) -> bool:
    """Whether a name is that of a course in the curricula, also in its short form."""
    if not name.strip():
        return False
    names = await db.scalars(
        select(CurriculumCourse.course_name)
        .join(Document, Document.id == CurriculumCourse.document_id)
        .where(reader_scope(user))
        .distinct()
    )
    return any(course_score(name, None, known) >= SAME_COURSE for known in names)


async def about(db: AsyncSession, user: CurrentUser, names: Sequence[str], course: str | None, limit: int) -> list[Row]:
    """Questions on a topic to teach it with. The names of the topic count in their order."""
    if course and _course(course, await _subjects(db, user)):
        return await on_topic(db, user, course, names, limit)
    found: dict[UUID, Row] = {}
    for name in names:
        for row in (await _find(db, user, PaperSearch(query=name[:300], limit=10)))[0]:
            found.setdefault(row[0].id, row)
    named = [row for row in found.values() if any(_says(row[0].question_text, name) for name in names)]
    # A model may name the wrong course, but then only questions that name the topic belong to it.
    rows = named or ([] if course else list(found.values())[:6])
    subjects = [row[1].subject_name for row in rows]
    usual = max(subjects, key=subjects.count, default=None)
    if not named and subjects.count(usual or "") < 3:
        return []  # A few that only sound alike.
    return [row for row in rows if row[1].subject_name == usual][:limit]


def _says(text: str, name: str, as_phrase: bool = False) -> bool:
    # "Banker's algorithm" is asked for as "bankers algorithm".
    plain = " ".join(re.findall(r"[a-z0-9]+", re.sub(r"['\u2019]", "", text.lower())))
    words = [
        word.removesuffix("s") if len(word) > 3 else word
        for word in re.findall(r"[a-z0-9]+", name.lower())
        if word not in ("of", "the")
    ]
    if as_phrase:
        return bool(words) and re.search(r"\b" + r"\w{0,3} ".join(words), plain) is not None
    return bool(words) and all(re.search(rf"\b{word}" + (r"\b" if len(word) < 3 else ""), plain) for word in words)


async def newest(db: AsyncSession, user: CurrentUser, course: str, lab: bool) -> tuple[PyqPaper, Document] | None:
    """The latest paper of a course to practise with, rather one of the reader's own branch when it is not much older.
    A lab evaluation is only like another one."""
    name = _course(course, await _subjects(db, user))
    if name is None:
        return None
    kind = PyqPaper.exam_type == "lab_evaluation"
    own = (
        case((_of_branches([user.department_code]), OWN_BRANCH_YEARS), else_=0) if user.department_code else literal(0)
    )
    row = (
        await db.execute(
            select(PyqPaper, Document)
            .join(Document, Document.id == PyqPaper.document_id)
            .where(reader_scope(user), func.lower(PyqPaper.subject_name) == name.lower(), kind if lab else ~kind)
            .order_by((PyqPaper.academic_year + own).desc(), PyqPaper.exam_type != "end_semester", PyqPaper.id)
            .limit(1)
        )
    ).first()
    return row._tuple() if row else None


async def _ranked(db: AsyncSession, base: Any, query: str, course: str | None) -> list[Row]:
    """Questions close in meaning and questions with the same words, merged into one ranking."""
    # Questions are stored with the name of their course in front, so the search is written the same way.
    vector = await get_embeddings().embed_query(f"{course}: {query}" if course else query)
    await db.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'"))
    distance = PyqQuestion.embedding.cosine_distance(vector).label("distance")
    every_word = func.plainto_tsquery("english", query)
    has_words: ColumnElement[bool] = PyqQuestion.search.op("@@")(every_word)
    if course:
        # The topic of the syllabus that a question belongs to, which its own words may not name.
        has_words = or_(has_words, func.to_tsvector("english", PyqQuestion.topic_tag).op("@@")(every_word))
    base = base.add_columns(distance, has_words.label("has_words"))
    by_meaning = base.order_by(distance).limit(CANDIDATES)
    by_words = (
        base.where(has_words).order_by(func.ts_rank_cd(PyqQuestion.search, every_word, 1).desc()).limit(CANDIDATES)
    )
    scores: dict[UUID, float] = {}
    found: dict[UUID, Row] = {}
    for ranking in (by_meaning, by_words):
        for rank, (question, paper, document, away, same_words) in enumerate((await db.execute(ranking)).all()):
            # The name of the course alone already brings every question of that course close.
            if not same_words and 1 - away < (CLOSE + 0.05 if course else CLOSE):
                continue
            scores[question.id] = scores.get(question.id, 0) + 1 / (60 + rank)
            found[question.id] = (question, paper, document)
    order = sorted(scores, key=lambda key: (-scores[key], -found[key][1].academic_year, found[key][0].position))
    return [found[key] for key in order]


async def _topics(db: AsyncSession, rules: list[ColumnElement[bool]]) -> list[TopicCount]:
    count = func.count(PyqQuestion.id)
    rows = await db.execute(
        select(
            PyqQuestion.topic_tag,
            func.min(PyqQuestion.unit_number),
            count,
            func.array_agg(PyqPaper.academic_year.distinct()),
        )
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(*rules, PyqQuestion.topic_tag.is_not(None))
        .group_by(PyqQuestion.topic_tag)
        .having(count > 1)
        .order_by(count.desc(), PyqQuestion.topic_tag)
        .limit(8)
    )
    return [
        TopicCount(topic=topic, unit_number=unit, questions=questions, years=sorted(years, reverse=True))
        for topic, unit, questions, years in rows
    ]


async def search(
    db: AsyncSession, user: CurrentUser, asked: PaperSearch
) -> tuple[list[QuestionItem], int, str | None, list[TopicCount]]:
    rows, total, course, topics = await _find(db, user, asked)
    return [_item(question, paper) for question, paper, _ in rows], total, course, topics


async def papers(db: AsyncSession, user: CurrentUser, asked: PaperSearch) -> tuple[list[PaperItem], int]:
    course = _course(asked.subject, await _subjects(db, user)) if asked.subject else None
    if asked.subject and course is None:
        return [], 0
    counted = select(func.count()).where(PyqQuestion.paper_id == PyqPaper.id).scalar_subquery()
    query = (
        select(PyqPaper, Document, counted)
        .join(Document, Document.id == PyqPaper.document_id)
        .where(reader_scope(user), *_facets(asked.model_copy(update={"unit_number": None, "marks_min": None}), course))
    )
    total = await db.scalar(select(func.count()).select_from(query.with_only_columns(PyqPaper.id).subquery())) or 0
    query = query.order_by(PyqPaper.academic_year.desc(), PyqPaper.subject_name, PyqPaper.id)
    rows = await db.execute(query.limit(asked.limit).offset(asked.offset))
    items = [
        PaperItem(
            id=paper.id,
            document_id=document.id,
            title=document.title or name_of(paper),
            subject_code=paper.subject_code,
            subject_name=paper.subject_name,
            branches=branches_of(paper),
            academic_year=paper.academic_year,
            exam_type=paper.exam_type,
            semester=paper.semester,
            questions=questions,
            page_count=document.page_count,
            source_url=document.source_url,
        )
        for paper, document, questions in rows
    ]
    return items, total


async def question(db: AsyncSession, user: CurrentUser, question_id: UUID, request_id: str) -> QuestionDetail:
    row = (
        await db.execute(
            select(PyqQuestion, PyqPaper, Document)
            .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
            .join(Document, Document.id == PyqQuestion.document_id)
            .where(PyqQuestion.id == question_id, reader_scope(user))
            .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
        )
    ).one_or_none()
    if row is None:
        raise MISSING
    found, paper, document = row
    return QuestionDetail(
        **_item(found, paper).model_dump(),
        title=document.title or name_of(paper),
        page_count=document.page_count,
        source_url=document.source_url,
        units_from=document.metadata_json.get("extraction", {}).get("units_from") if found.unit_number else None,
        request_id=request_id,
    )


async def choices(db: AsyncSession, user: CurrentUser, request_id: str) -> PaperChoices:
    """What the filters can be set to, from the papers this reader may open."""
    subjects = await _subjects(db, user)
    rows = await db.execute(
        select(PyqPaper.branch, PyqPaper.academic_year)
        .join(Document, Document.id == PyqPaper.document_id)
        .where(reader_scope(user))
        .distinct()
    )
    seen = [(branch, year) for branch, year in rows]
    return PaperChoices(
        subjects=[SubjectChoice(code=code, name=name, papers=count) for code, name, count in subjects],
        branches=sorted({code for branch, _ in seen for code in (branch or "").split(",") if code}),
        years=sorted({year for _, year in seen}, reverse=True),
        papers=sum(count for _, _, count in subjects),
        request_id=request_id,
    )


# --- In the chat ---


_MARKS = re.compile(r"\b(\d{1,2}|two|five|ten)[\s-]*marks?\b")
_NUMBERS = {"two": 2, "five": 5, "ten": 10}
# Wants a way through the whole course, not a list of questions.
_LOST = re.compile(
    r"\bknow(?:s|ing)? nothing\b|\b(?:don'?t|dont|didn'?t|didnt) (?:know|study|studied|prepare) an?y?thing\b"
)
_BY_UNIT = re.compile(r"\b(?:unit|module|chapter)[\s-]*wise\b|\b(?:each|every) (?:unit|module|chapter)\b")
_IMPORTANT = re.compile(
    r"\b(?:important|imp|(?:most )?(?:repeated|frequent|frequently asked|asked|expected|likely|probable)|predict\w*)\b"
    r".*\b(?:topics?|questions?|qns?|qs|portions?|chapters?|units?|pyqs?)\b"
    r"|\b(?:topics?|questions?|chapters?|units?) (?:are |is )?(?:asked |repeated |coming )(?:the )?most\b"
)


_GRADED = re.compile(
    r"\b(?:internals?|externals?|weight(?:age|ing)?|marks? (?:split|distribution)|evaluat\w+|assess\w+)\b"
)
_OF_THE_CAMPUS = re.compile(
    rf"{_GRADED.pattern}|\b(?:attendance|credits?|fees?|cgpa|sgpa|pass marks?|hostels?|scholarships?|revaluation"
    r"|supplementary|ab ?[1-4]|academic block|library|canteens?|mess|main gate|campus|shuttle"
    r"|warden|amrita|regulations?|minors?|honou?rs|placements?|faculty|professors?|hod)\b"
)
_TO_LEARN = re.compile(
    r"\b(?:teach|explain|quiz|practi[cs]e|solve|calculate|roadmap|projects?|prepare|study|learn|tips|plan)\b"
)
# "Explain k maps using previous year questions" wants a lesson, not a list.
_LESSON = re.compile(r"(?:(?:please|pls|can you|could you|now) )*(?:teach|explain)\b")
# The curricula print the credits of the plain degree only.
_ON_TOP = re.compile(r"\b(?:honou?rs?|minors?|dual degree)\b")


def sharpen(wanted: Lookup, message: str) -> Lookup:
    """Adds what a planning model tends to leave out, when the message says it in plain words."""
    text = message.lower()
    changed: dict[str, Any] = {}
    if wanted.about == "total_credits" and _ON_TOP.search(text):
        return Lookup(tool="search", query=message)
    if wanted.tool == "tutor" and _OF_THE_CAMPUS.search(text) and not _TO_LEARN.search(text):
        # The marks of a course are printed in its curriculum. A lesson would make them up.
        if wanted.course and _GRADED.search(text):
            return Lookup(tool="courses", course=wanted.course, programme=wanted.programme, about="evaluation")
        return Lookup(tool="search", query=message, area="campus")
    if wanted.tool == "papers" and wanted.topic and _LESSON.match(text):
        return wanted.model_copy(update={"tool": "tutor", "about": None})
    if wanted.tool in ("papers", "tutor") and _LOST.search(text) and wanted.course:
        return wanted.model_copy(update={"tool": "tutor", "topic": None, "about": None})
    if wanted.tool in ("papers", "tutor") and (_BY_UNIT.search(text) or _IMPORTANT.search(text)):
        changed = {"tool": "papers", "about": "by_unit" if _BY_UNIT.search(text) else "important_topics"}
        if wanted.about is None and wanted.course is None and wanted.topic:
            changed |= {"course": wanted.topic}
    elif wanted.tool == "papers" and wanted.about and wanted.course and wanted.topic:
        # A topic that the message names is wanted itself, not a list of what is asked most.
        if _says(text, wanted.topic) and course_score(wanted.topic, None, wanted.course) < SAME_COURSE:
            changed = {"about": None}
    if (wanted.tool == "papers" or changed) and (marks := _MARKS.search(text)):
        changed["marks"] = _NUMBERS.get(marks[1]) or int(marks[1])
    return wanted.model_copy(update=changed)


def clear(row: Row) -> tuple[bool, int]:
    """Sorts questions that can be read before those a scan has garbled, such as "Sl,ipName"."""
    return row[0].ocr_confidence is not None, len(
        re.findall(r"[a-z],[a-z]|~|\w'\w{4}|[a-z][A-Z]{2}[a-z]", row[0].question_text)
    )


def printed(rows: Sequence[Row], first: int = 1) -> tuple[list[Evidence], list[str]]:
    """The questions in words, copied from the papers, each with the number of its source."""
    evidence: list[Evidence] = []
    sources: dict[tuple[UUID, int], int] = {}
    lines: list[str] = []
    for number, (found, paper, document) in enumerate(rows, first):
        key = (document.id, found.page_number)
        if key not in sources:
            evidence.append(evidence_from(document, found.page_number, "Question paper", name_of(paper)))
            sources[key] = len(evidence)
        said = f"{number_of(found)}. {found.question_text}" + (f" [{found.marks} marks]" if found.marks else "")
        evidence[sources[key] - 1].content += f"\n{said}"
        marks = f", {found.marks} marks" if found.marks else ""
        shown = found.question_text
        shown = shown if len(shown) <= 320 else shown[:320].rsplit(" ", 1)[0] + " ..."
        lines.append(f"{number}. {shown} ({name_of(paper)}{marks}) [{sources[key]}]")
    return evidence, lines


def care(rows: Sequence[Row]) -> str:
    if any(found.ocr_confidence is not None for found, _, _ in rows):
        return "\n\nSome were read from a scanned page, so check the original for symbols and formulas."
    return f"\n\n{CHECK_FORMULAS}" if any(has_formulas(found.question_text) for found, _, _ in rows) else ""


async def _whole_course(
    db: AsyncSession, user: CurrentUser, wanted: Lookup, asked: PaperSearch, subjects: list[tuple[str | None, str, int]]
) -> Found:
    """What is asked most in a course, or its questions unit by unit."""
    named = wanted.course or wanted.topic or wanted.query
    if not named:
        choices = [f"Important topics for {name}" for name in dict.fromkeys(name for _, name, _ in subjects)]
        return Found(ask="For which course?", choices=choices[:6])
    course = _course(named, subjects)
    if course is None:
        return _nothing(f"No question papers of {named} have been added yet", subjects, named)
    query = (
        select(PyqQuestion, PyqPaper, Document)
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(reader_scope(user), *_facets(asked, course))
        .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
        .order_by(PyqPaper.academic_year.desc(), PyqPaper.id, PyqQuestion.position)
    )
    rows = [row._tuple() for row in await db.execute(query)]
    if wanted.about == "by_unit":
        units: dict[int, list[Row]] = {}
        for row in rows:
            if row[0].unit_number:
                units.setdefault(row[0].unit_number, []).append(row)
        if not units:
            return _nothing(f"The questions of {course} are not sorted by unit", subjects, course)
        chosen = [row for number in sorted(units) for row in units[number][:EACH_UNIT]]
        evidence, lines = printed(chosen)
        blocks, start = [], 0
        for number in sorted(units):
            here = lines[start : start + min(EACH_UNIT, len(units[number]))]
            start += len(here)
            blocks.append(f"**Unit {number}** ({len(units[number])} in all)\n\n" + "\n".join(here))
        text = f"Past questions of {course}, unit by unit:\n\n" + "\n\n".join(blocks) + care(chosen)
        ids = [str(row[0].id) for row in chosen]
        return Found(
            evidence, text, settled=True, computed=True, questions=ids, choices=[f"Important topics for {course}"]
        )
    topics: dict[str, list[Row]] = {}
    for row in rows:
        if row[0].topic_tag:
            topics.setdefault(row[0].topic_tag, []).append(row)
    ranked = sorted(topics.items(), key=lambda item: (-len({row[1].id for row in item[1]}), -len(item[1]), item[0]))
    if not ranked:
        return _nothing(f"The questions of {course} are not sorted by topic", subjects, course)
    papers = {row[1].id: row for row in rows}
    evidence, numbers = [], {}
    for number, (key, (_, paper, document)) in enumerate(papers.items(), 1):
        evidence.append(evidence_from(document, 1, "Question paper", name_of(paper)))
        numbers[key] = number
    said = []
    for place, (topic, having) in enumerate(ranked[:IN_CHAT], 1):
        where = dict.fromkeys(row[1].id for row in having)
        marks = sum(row[0].marks or 0 for row in having)
        unit = f" (unit {having[0][0].unit_number})" if having[0][0].unit_number else ""
        count = f"{len(having)} question{'s' if len(having) > 1 else ''} in {len(where)} of {len(papers)} papers"
        # The newest papers are enough to look it up.
        marked = "".join(f"[{numbers[key]}]" for key in list(where)[:NEWEST])
        for key in list(where)[:NEWEST]:
            evidence[numbers[key] - 1].content += f"\n{topic}"
        name = f"{topic[0].upper()}{topic[1:]}"
        said.append(f"{place}. **{name}**{unit}: {count}" + (f", {marks} marks" if marks else "") + f" {marked}")
    years = sorted({row[1].academic_year for row in rows})
    span = str(years[0]) if len(years) == 1 else f"{years[0]} to {years[-1]}"
    count = f"{len(papers)} papers" if len(papers) > 1 else "one paper"
    text = f"Asked most in {course}, from the {count} I have ({span}):\n\n" + "\n".join(said)
    text += "\n\nThis shows what came before, not what will come. A new paper can ask anything in the syllabus."
    names = [topic for topic, _ in ranked[:2]]
    return Found(
        evidence,
        text,
        settled=True,
        computed=True,
        choices=[*(f"Teach me {name}" for name in names), f"{course} questions unit wise"],
    )


def _nothing(said: str, subjects: list[tuple[str | None, str, int]], about: str) -> Found:
    """Nothing in the papers is no dead end: what there is, and what else helps."""
    have = list(dict.fromkeys(name for _, name, _ in subjects))
    held = f"papers of {', '.join(have)}"
    if len(have) > 8:
        near = {name: course_score(about, code, name) for code, name, _ in subjects}
        close = sorted((name for name, score in near.items() if score), key=lambda name: -near[name])[:3]
        # An earlier regulation can have had the course under a name of its own.
        close = close or get_close_matches(about.title(), have, 2, 0.7)
        held = f"papers of {len(have)} courses" + (f", such as {', '.join(close)}" if close else "")
    return Found(
        missing=f"{said}. I have {held}",
        final=True,
        choices=[f"Teach me {about}", f"Give me practice questions on {about}"],
    )


_WHICH_PAPERS = re.compile(
    r"(?:(?:which|what|how many|list|show|all|the|me|tell|of|are|there|is|do|does|you|u|we|it|this|app|have|has|got"
    r"|available|subjects?|courses?|added|uploaded|total|number|in|for|any|please|pls|here|with|old|previous|years?"
    r"|question|exam|papers?|pyqs?|qps?|now|so far|can|i|get|find|see) ?)+"
)
_COUNTS_PAPERS = re.compile(r"\bhow many\b|\b(?:which|what|list)\b.*\b(?:subjects?|courses?|papers|pyqs)\b")


async def held(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    """ "Which subjects have pyqs": the papers there are, counted by course."""
    text = " ".join(message.lower().split()).strip(" ?.!")
    if not re.search(r"\b(?:pyqs?|qps?|papers?)\b", text) or not _COUNTS_PAPERS.search(text):
        return None
    if not _WHICH_PAPERS.fullmatch(text):
        return None
    rows = await db.execute(
        select(PyqPaper, Document)
        .join(Document, Document.id == PyqPaper.document_id)
        .where(reader_scope(user))
        .order_by(PyqPaper.subject_name, PyqPaper.academic_year)
    )
    subjects: dict[str, list[tuple[PyqPaper, Document]]] = {}
    for paper, document in rows:
        subjects.setdefault(paper.subject_name or document.title or document.filename, []).append((paper, document))
    if not subjects:
        return Found(missing="No question papers have been added yet", final=True)
    count, courses = sum(map(len, subjects.values())), len(subjects)
    rest = ""
    if courses > MOST_COURSES:
        # The archive holds hundreds of courses, so the reader's own branch comes first and newest papers lead.
        mine = {n: p for n, p in subjects.items() if any(user.department_code in branches_of(paper) for paper, _ in p)}
        newest = sorted((mine or subjects).items(), key=lambda item: -max(p.academic_year or 0 for p, _ in item[1]))
        subjects = dict(sorted(newest[:MOST_COURSES]))
        whose = f" of {user.department_code}" if mine else ""
        rest = f"\n\nThese are {len(subjects)} courses{whose}. The Question papers page has them all."
    evidence, lines = [], []
    for name, papers in subjects.items():
        said = [f"{EXAM_NAMES.get(paper.exam_type, 'Exam')} {paper.academic_year or ''}".strip() for paper, _ in papers]
        document = papers[0][1]
        evidence.append(evidence_from(document, 1, "Question papers", f"{name}: {', '.join(said)}"))
        lines.append(f"| {name} | {', '.join(dict.fromkeys(said))} [{len(evidence)}] |")
    opening = f"I have **{count} question papers** of {courses} courses:"
    table = ["| Course | Papers |", "|---|---|", *lines]
    first = next(iter(subjects))
    return Found(
        evidence,
        direct="\n".join([opening, "", *table]) + rest,
        settled=True,
        computed=True,
        choices=[f"Important topics in {first}", f"Previous year questions of {first}"],
    )


# Other words for a topic, in the papers or in a question about them.
_ALSO = {
    "dp": ["dynamic programming"],
    "dynamic programming": ["dp algorithm"],
    "n queens": ["n queen", "nqueens", "queens problem", "queen problem"],
    "n queen": ["n queens", "nqueens", "queens problem", "queen problem"],
    "divide and conquer": ["divide & conquer", "dnc"],
    "critical section": ["mutual exclusion"],
    "deadlock": ["deadlocks", "bankers algorithm", "banker's algorithm"],
    "sjf": ["shortest job first"],
    "fcfs": ["first come first serve", "first come first served"],
    "rr": ["round robin"],
    "lru": ["least recently used"],
    "acid": ["acid properties"],
    "osi": ["osi model", "osi layers"],
    "dfa": ["deterministic finite"],
    "nfa": ["non deterministic finite", "nondeterministic finite"],
    "cfg": ["context free grammar"],
    "pda": ["pushdown automata", "push down automata"],
    "tm": ["turing machine"],
    "svm": ["support vector"],
    "pca": ["principal component"],
    "knn": ["k nearest", "nearest neighbour", "nearest neighbor"],
    "avl": ["avl tree"],
    "bst": ["binary search tree"],
    "scc": ["strongly connected"],
    "np complete": ["np completeness", "npc"],
    "np completeness": ["np complete", "npc"],
    "er diagram": ["e r diagram", "entity relationship"],
    "er model": ["e r model", "entity relationship"],
    "normalization": ["normalize", "normal form", "3nf", "bcnf"],
    "normalisation": ["normalize", "normal form", "3nf", "bcnf"],
    "round robin": ["rr"],
    "k map": ["karnaugh", "kmap"],
    "kmap": ["karnaugh", "k map"],
    "mst": ["minimum spanning tree"],
    "bfs": ["breadth first"],
    "dfs": ["depth first"],
    "tsp": ["travelling salesman", "traveling salesman"],
    "lcs": ["longest common subsequence"],
}
_LOOSE = re.compile(r"\b(?:algorithms?|problems?|concepts?|methods?|techniques?|based|theorems?|topics?)\b")
MOST_NAMED = 400


def names_of(topic: str) -> list[str]:
    """The topic and what else it is called: "dp" and "dynamic programming"."""
    plain = " ".join(topic.lower().split())
    return list(dict.fromkeys([plain, *_ALSO.get(plain, []), *_ALSO.get(plain.removesuffix("s"), [])]))


def _names_of(topic: str) -> tuple[list[str], list[str]]:
    """The names of a topic, and what to look for when no question has them: "greedy" for "greedy algorithms"."""
    names = names_of(topic)
    looser = " ".join(_LOOSE.sub(" ", names[0]).split())
    # "Subnetting" is printed as "subnet mask", and "pipelining" as "pipelined".
    stem = re.sub(r"(?:([a-z])\1)?ing\b", r"\1", names[0]) if len(names[0]) > 7 else names[0]
    return names, [name for name in (looser, stem) if len(name) > 1 and name not in names]


async def naming(
    db: AsyncSession,
    user: CurrentUser,
    topic: str,
    course: str | None,
    first: Sequence[str],
    amount: int | None = None,
    *,
    exam_type: str | None = None,
    years: tuple[int | None, int | None] = (None, None),
    unit: int | None = None,
    marks: int | None = None,
    heaviest: bool = False,
    as_phrase: bool = False,
) -> Found | None:
    """Questions that name a topic, of the courses in "first" before others. None when no question does, because the
    words may then mean something else."""
    parts = [part.strip() for part in re.split(r"\band\b|[,&/]", topic) if part.strip()]
    asked = PaperSearch(
        exam_type=exam_type,
        year_from=years[0],
        year_to=years[1],
        unit_number=unit,
        marks_min=marks,
        marks_max=marks,
    )
    base = (
        select(PyqQuestion, PyqPaper, Document)
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(reader_scope(user), *_facets(asked, course))
        .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
        .order_by(PyqPaper.academic_year.desc(), PyqPaper.id, PyqQuestion.position)
        .limit(MOST_NAMED)
    )
    found: dict[UUID, Row] = {}
    for part in [topic] if len(parts) < 2 else [topic, *parts]:
        rows = await _named_rows(db, base, part, as_phrase)
        found |= {row[0].id: row for row in rows if row[0].id not in found}
        if part == topic and rows:
            break
        if part != topic and not rows:
            return None  # Not every part of it is a topic.
    rows = list(found.values())
    if not rows:
        return None
    if heaviest:
        rows.sort(key=lambda row: -(row[0].marks or 0))
    if course is None:
        now = {name.lower() for name in first}
        mine = [row for row in rows if row[1].subject_name.lower() in now]
        own = [row for row in rows if user.department_code in branches_of(row[1])] or rows
        subjects = [row[1].subject_name for row in mine or own]
        usual = max(subjects, key=subjects.count)
        rows = [row for row in rows if row[1].subject_name in ({usual} if not mine else set(subjects))]
    rows.sort(key=lambda row: user.department_code not in branches_of(row[1]))
    shown = _shown(db, rows, amount, topic, course, marks)
    if heaviest:
        shown.direct = f"The papers don't rate their questions, so I went by the marks. {shown.direct}"
    return shown


async def tally(db: AsyncSession, user: CurrentUser, topic: str, course: str | None) -> list[Row]:
    """All past questions on a topic, of one course or of the course that has most of them."""
    base = (
        select(PyqQuestion, PyqPaper, Document)
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(reader_scope(user), *_facets(PaperSearch(), course))
        .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
        .order_by(PyqPaper.academic_year.desc(), PyqPaper.id, PyqQuestion.position)
        .limit(MOST_NAMED)
    )
    rows = await _named_rows(db, base, topic, False)
    own = [row for row in rows if user.department_code in branches_of(row[1])] or rows
    names = [row[1].subject_name for row in own]
    return [row for row in rows if course or row[1].subject_name == max(names, key=names.count)]


async def papers_held(db: AsyncSession, user: CurrentUser) -> dict[str, int]:
    """How many papers there are of each course, by its name in small letters."""
    held: dict[str, int] = {}
    for _, name, count in await _subjects(db, user):
        held[name.lower()] = held.get(name.lower(), 0) + count
    return held


async def _named_rows(db: AsyncSession, base: Any, topic: str, as_phrase: bool) -> list[Row]:
    same, looser = _names_of(topic)
    found: dict[UUID, Row] = {}
    for names in (same, *([name] for name in looser)):
        for name in names:
            words = func.plainto_tsquery("english", name)
            index = func.to_tsvector("english", PyqQuestion.topic_tag)
            rows = await db.execute(base.where(or_(PyqQuestion.search.op("@@")(words), index.op("@@")(words))))
            # The index knows "normal" for "normalization", so the words themselves have to be there.
            for row in (row._tuple() for row in rows):
                if any(_says(text or "", name, as_phrase) for text in (row[0].question_text, row[0].topic_tag)):
                    found.setdefault(row[0].id, row)
        if found:
            break
    # Several names were looked for one after the other, but the newest paper still comes first.
    return sorted(found.values(), key=lambda row: -row[1].academic_year)


# "More" after a list of questions asks for the next ones.
MORE = re.compile(
    r"(?:(?:show|give|send|tell|list|get|any|some|few|a few|i want|i need|need|want|can i (?:get|have)|are there"
    r"|is there"
    r"|the|\d{1,2}|me|us|please|pls) )*(?:(?:more|(?:the )?next(?: \d{1,2})?)"
    r"(?: (?:questions?|qns?|qs|pyqs?|ones?|of (?:them|these|those)|please|pls|like (?:these|this|that)|page|set))*"
    r"|(?:the )?(?:rest|remaining|others)(?: (?:of them|questions|qns|please|pls))*)"
)
_SEEN = "questions_seen"


def more_of(message: str, history: Sequence[Any]) -> tuple[str, set[str]] | None:
    """The question whose list goes on, and the questions that the reader has seen already."""
    replies = [one.evidence or {} for one in history if one.role == "assistant"]
    if not MORE.fullmatch(message) or not replies or not replies[-1].get("questions"):
        return None
    asked, seen = replies[-1].get("asked"), set[str]()
    for reply in reversed(replies):
        if not reply.get("questions") or reply.get("asked") != asked:
            break
        seen |= set(reply["questions"])
    return (asked, seen) if asked else None


def leave_out(db: AsyncSession, seen: set[str]) -> None:
    """For the rest of this request, a list goes on behind these questions."""
    db.info[_SEEN] = seen


def _shown(
    db: AsyncSession,
    rows: Sequence[Row],
    amount: int | None,
    topic: str | None,
    course: str | None,
    marks: int | None = None,
) -> Found:
    if seen := db.info.get(_SEEN):
        left = [row for row in rows if str(row[0].id) not in seen]
        if not left:
            return Found(missing=f"There are no more. You have seen all {len(rows)} of them", final=True)
        found = _shown_first(left, amount, topic, course, marks)
        count = len(found.questions)
        rest = f"the last {count} of {len(rows)}" if count == len(left) else f"{count} more of {len(rows)}"
        listed_now = (found.direct or "").split("\n\n", 1)[-1]
        found.direct = f"These are {rest} past questions{_that_are(topic, marks)}:\n\n{listed_now}"
        return found
    return _shown_first(rows, amount, topic, course, marks)


def _that_are(topic: str | None, marks: int | None) -> str:
    return (f" on {topic}" if topic else "") + (f" with {marks} marks" if marks else "")


def _shown_first(
    rows: Sequence[Row], amount: int | None, topic: str | None, course: str | None, marks: int | None
) -> Found:
    chosen = list(rows[: amount or IN_CHAT])
    evidence, lines = printed(chosen)
    subjects = list(dict.fromkeys(row[1].subject_name for row in rows))
    whose = course or (subjects[0] if len(subjects) == 1 else None)
    what = _that_are(topic, marks)
    from_ = f" in the papers of {whose}" if whose else " in the past papers"
    if amount or len(rows) == 1:
        said = f"{'This is a past question' if len(chosen) == 1 else 'These are past questions'}{what}{from_}:"
    else:
        said = f"I found {len(rows)} past questions{what}{from_}"
        said += f". These are {len(chosen)} of them, newest first:" if len(rows) > len(chosen) else ":"
    choices = ["Answer question 1", *([f"Teach me {topic}"] if topic else [])]
    choices += [f"Important topics for {whose}"] if whose else []
    text = f"{said}\n\n" + "\n".join(lines) + care(chosen)
    ids = [str(row[0].id) for row in chosen]
    return Found(evidence, direct=text, settled=True, computed=True, questions=ids, choices=choices)


async def of_course(
    db: AsyncSession,
    user: CurrentUser,
    course: str,
    amount: int | None,
    *,
    exam_type: str | None = None,
    years: tuple[int | None, int | None] = (None, None),
    heaviest: bool = False,
) -> Found | None:
    """Questions of one course on different topics, the newest first. "A tough one" is one with the most marks."""
    asked = PaperSearch(exam_type=exam_type, year_from=years[0], year_to=years[1])
    query = (
        select(PyqQuestion, PyqPaper, Document)
        .join(PyqPaper, PyqPaper.id == PyqQuestion.paper_id)
        .join(Document, Document.id == PyqQuestion.document_id)
        .where(reader_scope(user), *_facets(asked, course))
        .options(defer(PyqQuestion.embedding), defer(PyqQuestion.search))
        .order_by(PyqPaper.academic_year.desc(), PyqPaper.id, PyqQuestion.position)
    )
    rows = [row._tuple() for row in await db.execute(query)]
    if not rows:
        return None
    rows.sort(key=lambda row: user.department_code not in branches_of(row[1]))
    if heaviest:
        rows.sort(key=lambda row: -(row[0].marks or 0))
        found = _shown(db, rows, amount or 1, None, course)
        found.direct = f"The papers don't rate their questions, so I went by the marks. {found.direct}"
        return found
    if amount:
        # One question of each topic first.
        by_topic: dict[str, Row] = {}
        for row in rows:
            if row[0].topic_tag:
                by_topic.setdefault(row[0].topic_tag, row)
        varied = {row[0].id for row in by_topic.values()}
        rows = [*by_topic.values(), *(row for row in rows if row[0].id not in varied)]
    return _shown(db, rows, amount, None, course)


async def listing(db: AsyncSession, user: CurrentUser, wanted: Lookup) -> Found:
    """Questions in words, copied from the papers, so no language model is needed."""
    branch = match_programme(wanted.programme, ALIASES) if wanted.programme else None
    # A model may write "22" for the year.
    year = wanted.paper_year if wanted.paper_year and 1980 <= wanted.paper_year <= 2100 else None
    asked = PaperSearch(
        query=(wanted.topic or wanted.query or "")[:300],
        subject=wanted.course,
        exam_type={"midterm": "mid_semester", "end_semester": "end_semester"}.get(wanted.exam_type or ""),
        branches=[branch] if branch else [],
        year_from=year,
        year_to=year,
        unit_number=wanted.unit,
        marks_min=wanted.marks,
        marks_max=wanted.marks,
        limit=IN_CHAT,
        offset=min(len(db.info.get(_SEEN, ())), 1000),
    )
    subjects = await _subjects(db, user)
    if not subjects:
        return Found(missing="No question papers have been added yet", final=True)
    if wanted.about in ("important_topics", "by_unit"):
        return await _whole_course(db, user, wanted, asked, subjects)
    rows, total, course, _ = await _find(db, user, asked)
    if asked.offset and not rows:
        return Found(missing="There are no more. You have seen all of them", final=True)
    if not rows:
        if wanted.course and _course(wanted.course, subjects) is None:
            return _nothing(
                f"No question papers of {wanted.course} have been added yet", subjects, asked.query or wanted.course
            )
        about = " in ".join(filter(None, [asked.query or None, wanted.course or course])) or "that"
        when = (f" for {branch}" if branch else "") + (f" from {wanted.paper_year}" if wanted.paper_year else "")
        when += f" with {wanted.marks} marks" if wanted.marks else ""
        said = f"I found no question about {about}{when} in the papers that have been added"
        return _nothing(said, subjects, asked.query or wanted.course or "this topic")
    evidence, lines = printed(rows)
    more = f"\n\nThe Question papers page shows all {total}, with the original of each." if total > len(rows) else ""
    topic_said = asked.query if asked.query and not course else (_split_course(asked.query, subjects)[0] or None)
    parts = [
        f"on {topic_said}" if topic_said else None,
        f"of unit {wanted.unit}" if wanted.unit else None,
        f"with {wanted.marks} marks" if wanted.marks else None,
        f"in the {EXAM_NAMES[asked.exam_type].lower()} papers" if asked.exam_type else None,
        f"of {course}" if course else None,
        f"for {branch}" if branch else None,
        f"from {year}" if year else None,
    ]
    count = f"{total} past question{'' if total == 1 else 's'}"
    intro = " ".join(["I found", count, *filter(None, parts)])
    if asked.offset:
        intro += f". These are {len(rows)} more"
    elif total > len(rows):
        intro += f". These are the {'closest' if topic_said else 'newest'} {len(rows)}"
    intro += ":"
    topic = [f"Teach me {asked.query}"] if wanted.topic and len(asked.query) <= 60 else []
    return Found(
        evidence,
        direct=f"{intro}\n\n" + "\n".join(lines) + more + care(rows),
        settled=True,
        computed=True,
        questions=[str(row[0].id) for row in rows],
        choices=["Answer question 1", *topic],
    )
