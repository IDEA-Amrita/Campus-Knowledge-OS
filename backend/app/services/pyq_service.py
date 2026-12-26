"""Question papers: storing them, finding questions across branches and years, and what is asked most."""

import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Text, and_, cast, func, insert, or_, select, text, true
from sqlalchemy.dialects.postgresql import ARRAY, array
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.ai.embeddings import get_embeddings
from app.core.exceptions import AppError
from app.models import CurriculumChunk, CurriculumCourse, Document, PyqPaper, PyqQuestion
from app.processing.pyq.topic_tagger import Unit, tag
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.schemas.pyq import (
    PaperChoices,
    PaperItem,
    PaperSearch,
    QuestionDetail,
    QuestionItem,
    Region,
    SubjectChoice,
    TopicCount,
)
from app.services.lookup_service import Found, evidence_from
from app.services.programmes import ALIASES, course_score, match_programme
from app.services.rbac import reader_scope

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
IN_CHAT = 8
MIN_NAME_SIMILARITY = 0.6
MISPRINTED_NAME = 0.35  # Enough when the code is the same.


CHECK_FORMULAS = (
    "Fractions and other formulas can come out wrong in this text. Open the source to see the question as printed."
)


def has_formulas(text: str) -> bool:
    return re.search(r"[\U0001d400-\U0001d7ff\u2211\u222b^]", text) is not None


def name_of(paper: PyqPaper) -> str:
    code = f"{paper.subject_code} " if paper.subject_code and paper.subject_code != paper.subject_name else ""
    return f"{code}{paper.subject_name}, {EXAM_NAMES[paper.exam_type].lower()} {paper.academic_year}"


def number_of(question: PyqQuestion) -> str:
    return f"{question.question_number}{question.sub_question or ''}"


# --- Storing ---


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
    name = found.course_name if found.course_code == paper["subject_code"] else paper["subject_name"]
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


def _branches(paper: PyqPaper) -> list[str]:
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
        topic=question.topic_tag,
        unit_number=question.unit_number,
        page_number=question.page_number,
        bbox=Region.model_validate(question.bbox) if question.bbox else None,
        subject_code=paper.subject_code,
        subject_name=paper.subject_name,
        branches=_branches(paper),
        academic_year=paper.academic_year,
        exam_type=paper.exam_type,
    )


Row = tuple[PyqQuestion, PyqPaper, Document]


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
        order = (PyqPaper.academic_year.desc(), PyqPaper.subject_name, PyqPaper.id, PyqQuestion.position)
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


def _says(text: str, name: str) -> bool:
    plain = " ".join(re.findall(r"[a-z0-9]+", text.lower()))
    words = [word.removesuffix("s") for word in re.findall(r"[a-z0-9]+", name.lower()) if word not in ("of", "the")]
    return bool(words) and all(re.search(rf"\b{word}", plain) for word in words)


async def newest(db: AsyncSession, user: CurrentUser, course: str, lab: bool) -> tuple[PyqPaper, Document] | None:
    """The latest paper of a course to practise with. A lab evaluation is only like another one."""
    name = _course(course, await _subjects(db, user))
    if name is None:
        return None
    kind = PyqPaper.exam_type == "lab_evaluation"
    row = (
        await db.execute(
            select(PyqPaper, Document)
            .join(Document, Document.id == PyqPaper.document_id)
            .where(reader_scope(user), func.lower(PyqPaper.subject_name) == name.lower(), kind if lab else ~kind)
            .order_by(PyqPaper.academic_year.desc(), PyqPaper.exam_type != "end_semester", PyqPaper.id)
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
    has_words = PyqQuestion.search.op("@@")(every_word)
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
            branches=_branches(paper),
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


async def listing(db: AsyncSession, user: CurrentUser, wanted: Lookup) -> Found:
    """Questions in words, copied from the papers, so no language model is needed."""
    branch = match_programme(wanted.programme, ALIASES) if wanted.programme else None
    asked = PaperSearch(
        query=(wanted.topic or wanted.query or "")[:300],
        subject=wanted.course,
        exam_type={"midterm": "mid_semester", "end_semester": "end_semester"}.get(wanted.exam_type or ""),
        branches=[branch] if branch else [],
        year_from=wanted.paper_year,
        year_to=wanted.paper_year,
        unit_number=wanted.unit,
        limit=IN_CHAT,
    )
    if not await _subjects(db, user):
        return Found(missing="No question papers have been added yet", final=True)
    rows, total, course, _ = await _find(db, user, asked)
    about = " in ".join(filter(None, [asked.query or None, wanted.course or course])) or "that"
    if not rows:
        when = (f" for {branch}" if branch else "") + (f" from {wanted.paper_year}" if wanted.paper_year else "")
        return Found(missing=f"I found no question about {about}{when} in the papers that have been added", final=True)
    evidence, sources = [], {}
    lines: list[str] = []
    for found, paper, document in rows:
        key = (document.id, found.page_number)
        said = f"{number_of(found)}. {found.question_text}" + (f" [{found.marks} marks]" if found.marks else "")
        if key not in sources:
            sources[key] = evidence_from(document, found.page_number, "Question paper", name_of(paper))
            evidence.append(sources[key])
        sources[key].content += f"\n{said}"
        marks = f", {found.marks} marks" if found.marks else ""
        shown = (
            found.question_text
            if len(found.question_text) <= 320
            else found.question_text[:320].rsplit(" ", 1)[0] + " ..."
        )
        lines.append(f"{len(lines) + 1}. {shown} ({name_of(paper)}{marks}) [{evidence.index(sources[key]) + 1}]")
    more = f"\n\nThe Question papers page shows all {total}, with the original of each." if total > len(rows) else ""
    intro = "This question matches:" if total == 1 else "These questions match:"
    if any(found.ocr_confidence is not None for found, _, _ in rows):
        more += "\n\nSome were read from a scanned page, so check the original for symbols and formulas."
    elif any(has_formulas(found.question_text) for found, _, _ in rows):
        more += f"\n\n{CHECK_FORMULAS}"
    return Found(
        evidence,
        direct=f"{intro}\n\n" + "\n".join(lines) + more,
        settled=True,
        questions=[str(row[0].id) for row in rows],
        choices=["Answer question 1"],
    )
