"""Class updates: what teachers and class representatives tell one class, and the study plan made from it."""

import re
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import ColumnElement, and_, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models import ClassUpdate, CurriculumCourse, Document, ExamEntry, TimetableEntry, User
from app.schemas.auth import CurrentUser
from app.schemas.class_update import (
    ClassName,
    ClassOption,
    Draft,
    PostingChoices,
    PostRequest,
    RepRequest,
    TopicItem,
    TopicTick,
    UpdateItem,
    UpdateKind,
    UpdateList,
)
from app.services import audit, calendar_service, quick_plan, study_service
from app.services.lookup_service import Found, current_semester, evidence_from, shifted
from app.services.programmes import course_named_in, course_score, initials
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

Exam = tuple[ExamEntry, Document]
INDIA = timezone(timedelta(hours=5, minutes=30))
PAGE = "/class"  # Where a source of an answer opens.
MISSING = AppError(404, "NOT_FOUND", "That update doesn't exist or isn't yours to change")
NO_SECTION = "I only see updates for your whole batch, because your section isn't set. Choose it under Class updates."
MOST_IN_CHAT = 15
SURE_COURSE = 0.9
DAYS_AHEAD = 60


def _day(value: date) -> str:
    return f"{value:%A}, {value.day} {value:%B %Y}"


def class_name(item: ClassName | ClassUpdate) -> str:
    section = f" {item.section}" if item.section else ""
    return f"{item.department_code}{section}, {item.batch_year} batch"


# --- Who may do what --------------------------------------------------------------------------------


def visible_to(user: CurrentUser) -> ColumnElement[bool]:
    """Students see their own class. Teachers see what they posted and their department, administrators as usual."""
    update = ClassUpdate
    # What a student added for themselves is nobody else's business, administrators included.
    live = and_(update.status == "active", or_(update.only_for.is_(None), update.only_for == user.id))
    if user.role == "platform_admin":
        return live
    if user.role != "student":
        return and_(live, or_(update.posted_by == user.id, update.department_code == user.department_code))
    if not user.department_code or not user.batch_year:
        return false()
    section = (
        or_(update.section.is_(None), update.section == user.section) if user.section else update.section.is_(None)
    )
    return and_(live, update.department_code == user.department_code, update.batch_year == user.batch_year, section)


def may_post(user: CurrentUser, wanted: ClassName) -> bool:
    if user.role == "student":
        mine = (user.department_code, user.batch_year, user.section)
        return user.is_class_rep and mine == (wanted.department_code, wanted.batch_year, wanted.section)
    # Teachers often teach other departments, so they may write to any class. Their name is shown with it.
    return user.role != "department_admin" or wanted.department_code == user.department_code


def _may_change(user: CurrentUser, update: ClassUpdate) -> bool:
    if update.only_for:
        return update.only_for == user.id
    if update.posted_by == user.id:
        return may_post(user, ClassName.model_validate(update, from_attributes=True))
    if user.role == "department_admin":
        return update.department_code == user.department_code
    return user.role == "platform_admin"


# --- The page ---------------------------------------------------------------------------------------


def _item(update: ClassUpdate, user: CurrentUser) -> UpdateItem:
    return UpdateItem.model_validate(update).model_copy(
        update={"can_edit": _may_change(user, update), "private": update.only_for is not None}
    )


async def updates(db: AsyncSession, user: CurrentUser, today: date, past: bool, request_id: str) -> UpdateList:
    when = ClassUpdate.due_date < today if past else ClassUpdate.due_date >= today
    order = ClassUpdate.due_date.desc() if past else ClassUpdate.due_date
    found = await db.scalars(
        select(ClassUpdate)
        .where(visible_to(user), when)
        .order_by(order, ClassUpdate.due_time.nulls_last(), ClassUpdate.id)
        .limit(200)
    )
    rows = found.all()
    needs = user.role == "student" and not user.section
    items = [_item(row, user) for row in rows]
    if user.role == "student" and not past:
        for row, item in zip(rows, items, strict=True):
            item.study = await _to_study(db, user, row)
    return UpdateList(items=items, needs_section=needs, request_id=request_id)


async def _to_study(db: AsyncSession, user: CurrentUser, update: ClassUpdate) -> list[TopicItem]:
    if update.kind not in ("evaluation", "assignment"):
        return []
    task = await study_service.task_from(db, user, update, _evidence(update))
    await study_service.remember(db, user, [task])
    return [TopicItem(name=part.name, covers=part.covers, done=part.done_on is not None) for part in task.parts]


async def tick(db: AsyncSession, user: CurrentUser, update_id: UUID, asked: TopicTick, today: date) -> UpdateItem:
    update = await db.scalar(select(ClassUpdate).where(ClassUpdate.id == update_id, visible_to(user)))
    if update is None or user.role != "student":
        raise AppError(404, "NOT_FOUND", "That update doesn't exist or isn't for your class")
    task = await study_service.task_from(db, user, update, _evidence(update))
    if not await study_service.mark(db, user, task, asked.topic, asked.done, today):
        raise AppError(404, "NOT_FOUND", "This topic isn't part of the update any more. Load the page again")
    await db.commit()
    await db.refresh(update)
    item = _item(update, user)
    item.study = await _to_study(db, user, update)
    return item


async def choices(db: AsyncSession, user: CurrentUser, today: date, request_id: str) -> PostingChoices:
    """The classes this account may write to, from the timetables of this semester."""
    can_post = user.role != "student" or user.is_class_rep
    classes: list[ClassOption] = []
    if user.role == "student" and can_post and user.department_code and user.batch_year and user.section:
        semester = current_semester(user.batch_year, today)
        classes = [
            ClassOption(
                department_code=user.department_code,
                batch_year=user.batch_year,
                semester=semester,
                sections=[user.section],
            )
        ]
    elif can_post:
        entry = TimetableEntry
        rows = await db.execute(
            select(entry.department_code, entry.semester, entry.section)
            .join(Document, Document.id == entry.document_id)
            .where(reader_scope(user), func.lower(entry.degree) == "btech")
            .where(entry.department_code == user.department_code if user.role == "department_admin" else true())
            .distinct()
            .order_by(entry.department_code, entry.semester, entry.section)
        )
        found: dict[tuple[str, int], list[str]] = {}
        for code, semester, section in rows:
            found.setdefault((code, semester), []).append(section)
        for (code, semester), sections in found.items():
            batch = batch_in(semester, today)
            if current_semester(batch, today) == semester:  # Timetables of the last semester are over.
                option = {"department_code": code, "batch_year": batch, "semester": semester, "sections": sections}
                classes.append(ClassOption.model_validate(option))
    return PostingChoices(can_post=can_post, can_appoint=user.role != "student", classes=classes, request_id=request_id)


def batch_in(semester: int, today: date) -> int:
    """The batch that is in this semester now, or in the closest one of the same year."""
    started = today.year if today.month >= 6 else today.year - 1
    return started - (semester + 1) // 2 + 1


async def _course(
    db: AsyncSession, user: CurrentUser, department: str, batch: int | None, text: str
) -> CurriculumCourse | None:
    """The course that a line of text names, the ones of the running semester first."""
    course = CurriculumCourse
    rows = list(
        await db.scalars(
            select(course)
            .join(Document, Document.id == course.document_id)
            .where(reader_scope(user), course.department_code == department)
            .order_by(course.regulation_year.desc(), course.course_code)
        )
    )
    fitting = [row for row in rows if batch is None or int(row.regulation_year) <= batch] or rows
    if not fitting:
        return None
    newest = [row for row in fitting if row.regulation_year == fitting[0].regulation_year]
    if code := re.search(r"\b\d{2}\s?[a-z]{2,4}\s?\d{3}[a-z]?\b", text, re.IGNORECASE):
        wanted = re.sub(r"\s", "", code[0]).upper()
        return next((row for row in rows if row.course_code == wanted), None)
    now = current_semester(batch, calendar_today()) if batch else None
    for group in ([row for row in newest if now and row.semester == now], [r for r in newest if r.semester], newest):
        if name := _named(text, group):
            return max(group, key=lambda row: course_score(name, row.course_code, row.course_name))
    return None


_SHORT_WORDS = set("am an as at be by do go he hi if in is it me my no of on or pm so to up us we".split())


def _named(text: str, rows: Sequence[CurriculumCourse]) -> str | None:
    if name := course_named_in(text, [(row.course_name, row.course_code) for row in rows]):
        return name
    # Two letters, such as "os", are too short to look for in every question, but not in one line about a class.
    for word in re.findall(r"\b[a-z]{2}\b", text.lower()):
        if word not in _SHORT_WORDS and sum(word in initials(row.course_name) for row in rows) == 1:
            return str(word)
    return next((row.course_name for row in rows if course_score(text, None, row.course_name) >= SURE_COURSE), None)


def calendar_today() -> date:
    return datetime.now(INDIA).date()


# --- Reading one line -------------------------------------------------------------------------------

_KINDS: tuple[tuple[UpdateKind, re.Pattern[str]], ...] = (
    (
        "class_change",
        re.compile(
            r"\b(?:no class(?:es)?|class(?:es)? (?:is |are )?(?:cancel\w*|off|shifted|moved|postponed)|extra class"
            r"|cancel+ed|resched\w+|postponed?|preponed?|compensat\w+ class)\b"
        ),
    ),
    ("assignment", re.compile(r"\b(?:assignments?|submissions?|submit|homework|records?|reports?)\b")),
    (
        "evaluation",
        re.compile(r"\b(?:eval(?:uation)?s?|quiz(?:zes)?|tests?|viva|exams?|reviews?|midterms?|presentations?)\b"),
    ),
)
_WHAT = re.compile(
    r"\b((?:(?:lab|theory|class|mini|surprise|project|internal|periodical|unit|online|model)\s+){0,2}"
    r"(?:eval(?:uation)?|quiz|test|viva|exam|review|assignment|submission|record|report|homework|presentation))s?"
    r"(?:\s*(?:no\.?|number|-|#)?\s*(\d{1,2})(?!\s*(?:am|pm|st|nd|rd|th|[:./]\d)\b))?\b"
)
_TOPICS = re.compile(r"\b(?:topics?|portions?|syllabus|covering|covers)\b\s*(?:is|are|includes?)?\s*[:=-]?\s*", re.I)
_CLOCK = re.compile(
    r"\b(?:at\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*([ap])\.?m\b\.?|\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\b", re.I
)
_NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{4}|\d{2}))?\b")
_WEEKDAY = re.compile(
    r"\b(?:(next)\s+|this\s+|coming\s+|on\s+)?(mon|tues?|wed(?:nes)?|thurs?|fri|satu?r?|sun)(?:day)?\b", re.I
)
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_VENUE = re.compile(r"\b(?:venue|room|hall)\s*(?:is|no\.?)?\s*[:=-]?\s*([\w-]+(?:\s+[A-Z]?\d[\w-]*)?)", re.I)
_BATCH = re.compile(r"\b(20[12]\d)\s*batch\b|\bbatch\s*(?:of\s*)?(20[12]\d)\b", re.I)


def _date_in(text: str, today: date) -> date | None:
    if day := calendar_service.day_named(text, today):
        return day if day >= today else _on(day.year + 1, day.month, day.day)
    for found in _NUMERIC.finditer(text):
        # In India the day comes first.
        year = int(found[3]) + (2000 if len(found[3]) == 2 else 0) if found[3] else today.year
        day = _on(year, int(found[2]), int(found[1]))
        if day and day < today and not found[3]:
            day = _on(year + 1, int(found[2]), int(found[1]))
        if day:
            return day
    if named := _WEEKDAY.search(text):
        ahead = (_DAYS.index(named[2][:3].lower()) - today.weekday()) % 7
        if named[1]:  # "next friday" is the one of next week.
            ahead += 7 if today.weekday() + ahead <= 6 else 0
        return today + timedelta(ahead)
    return None


def day_in(text: str, today: date) -> date | None:
    return _date_in(text, today)


def _on(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _time_in(text: str) -> time | None:
    found = _CLOCK.search(text)
    if not found:
        return None
    if found[3]:
        hour = int(found[1]) % 12 + (12 if found[3].lower() == "p" else 0)
        return time(hour, int(found[2] or 0)) if int(found[1]) <= 12 and int(found[2] or 0) < 60 else None
    hour = int(found[4])
    return time(hour + 12 if hour < 8 else hour, int(found[5]))  # Classes start at 8, so 2:00 is after noon.


async def read_line(db: AsyncSession, user: CurrentUser, text: str, today: date, request_id: str) -> Draft:
    """ "jan 7 cseb lab eval 2 daa topic: backtracking + dp" as fields. Only fixed rules, so nothing is made up."""
    text = " ".join(text.split())
    about = _TOPICS.split(text, maxsplit=1)
    head, topics = about[0], about[1].strip(" .") if len(about) == 2 else None
    plain = head.lower()
    kind: UpdateKind = next((name for name, words in _KINDS if words.search(plain)), "other")
    draft = Draft(kind=kind, title=text[:200], topics=topics or None, request_id=request_id)
    draft.due_date, draft.due_time = _date_in(head, today) or _date_in(text, today), _time_in(head)
    if venue := _VENUE.search(head):
        draft.venue = venue[1]
    if user.role == "student":
        draft.department_code, draft.batch_year, draft.section = user.department_code, user.batch_year, user.section
    else:
        if programme := quick_plan.PROGRAMME.search(plain):
            draft.department_code = quick_plan.NAMES[programme[1]]
            draft.section = programme[2].upper() if programme[2] else None
        draft.department_code = draft.department_code or user.department_code
        if section := quick_plan.SECTION.search(plain):
            draft.section = (section[1] or section[2]).upper()
        if semester := quick_plan.semester_in(plain):
            draft.batch_year = batch_in(semester, today)
        elif batch := _BATCH.search(plain):
            draft.batch_year = int(batch[1] or batch[2])
    if draft.department_code:
        course = await _course(db, user, draft.department_code, draft.batch_year, head)
        if course:
            draft.course = f"{course.course_code} {course.course_name}"
            if draft.batch_year is None and course.semester:
                batch_year = batch_in(course.semester, today)
                if current_semester(batch_year, today) == course.semester:
                    draft.batch_year = batch_year
    if kind in ("evaluation", "assignment") and (what := _WHAT.search(plain)):
        name = re.sub(r"\beval\b", "evaluation", what[1])
        draft.title = name[0].upper() + name[1:] + (f" {what[2]}" if what[2] else "")
    return draft


# --- Changing ---------------------------------------------------------------------------------------


async def _fill(db: AsyncSession, user: CurrentUser, update: ClassUpdate, asked: PostRequest, today: date) -> None:
    if update.only_for:
        if not user.department_code or not user.batch_year:
            raise AppError(409, "CONFLICT", "Your account has no department or batch yet, so nothing can be added")
        own = {"department_code": user.department_code, "batch_year": user.batch_year, "section": user.section}
        asked = asked.model_copy(update=own)
    elif not may_post(user, asked):
        raise AppError(403, "FORBIDDEN", "You can't post to this class")
    if asked.due_date < today:
        raise AppError(422, "VALIDATION_ERROR", "This date is already over")
    if asked.due_date > today + timedelta(366):
        raise AppError(422, "VALIDATION_ERROR", "This date is more than a year away")
    same = [
        # Only what this reader sees. Someone else's own entry must not show in the message below.
        visible_to(user) if update.only_for else and_(ClassUpdate.status == "active", ClassUpdate.only_for.is_(None)),
        ClassUpdate.department_code == asked.department_code,
        ClassUpdate.batch_year == asked.batch_year,
        ClassUpdate.section == asked.section if asked.section else ClassUpdate.section.is_(None),
        ClassUpdate.due_date == asked.due_date,
        func.lower(ClassUpdate.title) == asked.title.lower(),
    ]
    code, name = None, asked.course
    if asked.course:
        found = await _course(db, user, asked.department_code, asked.batch_year, asked.course)
        if found:
            code, name = found.course_code, found.course_name
    same.append(ClassUpdate.course_name == name if name else ClassUpdate.course_name.is_(None))
    if update.id:
        same.append(ClassUpdate.id != update.id)
    if earlier := await db.scalar(select(ClassUpdate).where(*same).limit(1)):
        whose = (
            "You already added this" if earlier.only_for else f"{earlier.posted_name} already posted this for the class"
        )
        raise AppError(409, "CONFLICT", whose)
    for field in ("department_code", "batch_year", "section", "kind", "title", "topics", "due_date", "due_time"):
        setattr(update, field, getattr(asked, field))
    update.venue, update.details, update.course_code, update.course_name = asked.venue, asked.details, code, name


async def post(db: AsyncSession, request: Request, user: CurrentUser, asked: PostRequest, today: date) -> UpdateItem:
    if asked.private and user.role != "student":
        raise AppError(422, "VALIDATION_ERROR", "Only students keep a study plan, so this has to go to a class")
    update = ClassUpdate(posted_by=user.id, posted_name=user.full_name, only_for=user.id if asked.private else None)
    await _fill(db, user, update, asked, today)
    db.add(update)
    await db.flush()
    audit.record(db, request, "class_update.posted", user.id, "class_update", update.id, to=_whose(update))
    await db.commit()
    await db.refresh(update)
    return _item(update, user)


def _whose(update: ClassUpdate) -> str:
    return "only the student" if update.only_for else class_name(update)


async def _changeable(db: AsyncSession, user: CurrentUser, update_id: UUID) -> ClassUpdate:
    update = await db.scalar(
        select(ClassUpdate).where(ClassUpdate.id == update_id, ClassUpdate.status == "active").with_for_update()
    )
    if update is None or not _may_change(user, update):
        raise MISSING
    return update


async def change(
    db: AsyncSession, request: Request, user: CurrentUser, update_id: UUID, asked: PostRequest, today: date
) -> UpdateItem:
    update = await _changeable(db, user, update_id)
    await _fill(db, user, update, asked, today)
    audit.record(db, request, "class_update.changed", user.id, "class_update", update.id, to=_whose(update))
    await db.commit()
    await db.refresh(update)
    return _item(update, user)


async def withdraw(db: AsyncSession, request: Request, user: CurrentUser, update_id: UUID) -> None:
    update = await _changeable(db, user, update_id)
    update.status = "withdrawn"
    audit.record(db, request, "class_update.withdrawn", user.id, "class_update", update.id)
    await db.commit()


# --- Class representatives --------------------------------------------------------------------------


def _students_of(user: CurrentUser) -> ColumnElement[bool]:
    """Teachers and department administrators choose among the students of their own department."""
    own = true() if user.role == "platform_admin" else User.department_code == user.department_code
    return and_(User.role == "student", User.is_active, own)


async def representatives(db: AsyncSession, user: CurrentUser) -> list[User]:
    query = select(User).where(_students_of(user), User.is_class_rep)
    return list(await db.scalars(query.order_by(User.batch_year.desc(), User.section, User.full_name)))


async def appoint(db: AsyncSession, request: Request, user: CurrentUser, asked: RepRequest) -> None:
    student = await db.scalar(select(User).where(_students_of(user), func.lower(User.email) == asked.email.lower()))
    if student is None:
        raise AppError(404, "NOT_FOUND", "No student of your department has this email address")
    if not student.department_code or not student.batch_year:
        raise AppError(409, "CONFLICT", "This account has no department or batch, so it belongs to no class")
    student.section, student.is_class_rep = asked.section, True
    audit.record(db, request, "class_rep.appointed", user.id, "user", student.id, section=asked.section)
    await db.commit()


async def dismiss(db: AsyncSession, request: Request, user: CurrentUser, student_id: UUID) -> None:
    student = await db.scalar(select(User).where(_students_of(user), User.id == student_id, User.is_class_rep))
    if student is None:
        raise AppError(404, "NOT_FOUND", "That student isn't a class representative of your department")
    student.is_class_rep = False
    audit.record(db, request, "class_rep.removed", user.id, "user", student.id)
    await db.commit()


# --- In the chat ------------------------------------------------------------------------------------

_WORK = (
    r"(?:evaluations?|evals?|assignments?|submissions?|quiz(?:zes)?|(?:class |lab |unit )?tests?|viva|lab exams?"
    r"|class updates?)"
)
_ASKS = re.compile(
    rf"\b{_WORK}\b|\b(?:what|anything|something|assignments?)(?: all)?(?:'?s| is| are| was)? (?:due|posted)\b"
    r"|\bdue (?:today|tomorrow|this week|next week)\b"
)
# A quiz, a viva and an assignment are asked for by name. A "test" can be any of them.
_KIND_ASKED = (
    ("quiz", r"quiz(?:zes)?", r"\bquiz"),
    ("viva", r"vivas?", r"\bviva"),
    ("lab evaluation", r"lab (?:evaluations?|evals?|tests?|exams?)", r"\blab\b"),
    ("assignment", r"assignments?|submissions?|homeworks?", r"assignment|submi|record|report|homework"),
)
# "I finished my hostel form" is no progress in a study plan.
_NO_TOPIC = re.compile(
    r"\b(?:forms?|fees?|hostel|registration|applications?|lunch|breakfast|dinner|food|class(?:es)?|exams?|tests?|quiz"
    r"|assignments?|records?|projects?|semester|sem|degree|course|courses|college|work|years?|payment|internship)\b"
)
_ASKS_WHERE = re.compile(r"\b(?:where|venue|rooms?|halls?)\b")
_JUST_NEXT = re.compile(r"\bnext\b(?! (?:week|month|\w+ days?\b))")
_DAYS_LEFT = re.compile(r"\b(?:how many|no\.? of|number of) days?\b|\bdays (?:left|remaining|to go)\b|\bhow long\b")
_PAST_DAYS = 21
_SAID_WITH_IT = set(
    """a about all an and any anything are asked assignment assignments at be can class classes coming date day days
    deadline deadlines did do does due eval evals evaluation evaluations exam exams for from give go had has have held
    homework how i in is it its lab left list long many me month my next now of on or our over pending please portion
    portions posted quiz quizzes remaining scheduled section show study submission submissions syllabus tell test tests
    that the there this time till to today tomorrow topic topics unit until upcoming update updates venue viva was we
    week weekend what whats when where which will with you 1 2 3 one two three first second third after before been
    monday tuesday wednesday thursday friday saturday sunday sem semester internal happening conducted""".split()
)
_PLANNING = set(
    "plan plans planner schedule prepare timetable make give revise cover should shall could need to s".split()
)
_WHEN = re.compile(
    r"\b(?:this|next|coming|upcoming|today|tomorrow|week|month|when|due|any|pending|scheduled|have|there|deadlines?|days"
    r"|list|show|my|our|mon|tue|wed|thu|fri|sat|sun|(?:mon|tues|wednes|thurs|fri|satur|sun)day|date|topics?|portions?"
    r"|where|venue|rooms?|halls?|posted)\b"
)
# How a course is graded is in the curriculum, and a certificate or project submission is in a document.
_NOT_MINE = re.compile(
    r"\b(?:patterns?|schemes?|weightage|components?|marks?|policy|rules?|grad(?:e|ing)|revaluation|outcomes?|procedure"
    r"|(?:write|do|solve|finish|complete|make) (?:my|the|this|an?|me an?) (?:\w+ )?(?:assignment|homework|record)s?"
    r"|syllabus|format|certificates?|credits?|percentage|how (?:is|are|do|does|to|many(?! days)|much)|registration"
    r"|fees?|abet)\b"
)
_OWN = re.compile(r"\b(?:my|our|evals?|evaluations?|quiz(?:zes)?|class (?:tests?|updates?))\b")
_PLAN = re.compile(
    r"\bstudy (?:plan|schedule|planner|timetable)\b|\bplan (?:for )?(?:my|the|this|next|our|a|it)\b.*\b(?:week|study"
    r"|studies|evals?|evaluations?|tests?|days?|preparation)\b|\bplan (?:my )?(?:week|studies|preparation)\b"
    r"|\b(?:my|the|study) (?:study )?plan\b|\bre-?plan\b"
    r"|\bwhat (?:all )?(?:(?:should|shall|do|can|must) i|to) (?:study|revise|prepare|learn|cover)\b"
    r"|\bhow (?:should|do|can) i (?:prepare|plan|study)\b.*\b(?:week|evals?|evaluations?|tests?|quiz\w*|viva)\b"
)
# "What should I study today" names the day of studying, not the day of a test.
_STUDY_DAY = re.compile(
    r"\b(?:study|revise|prepare|learn|cover|plan)\b(?: (?:for|on|is|by))? (?:me )?(today|tonight|now|tomorrow)\b"
    r"|\b(today|tonight|tomorrow)(?:'?s)? (?:study )?plan\b"
)
_PROGRESS = re.compile(
    r"\bmy (?:study )?progress\b|\bhow (?:much|many\b.*) (?:have|did) i (?:finish|cover|complet|stud|done)\w*"
    r"|\bwhat(?:'?s| is| all is| topics are| all)? (?:left|remaining|pending)"
    r"(?: (?:to|for me to) (?:study|cover|do))?\s*\??$"
)
_FOLLOWS = re.compile(r"\b(?:plan|schedule|prepare|topics?|portions?|next week|this week|today|tomorrow|when|venue)\b")
# "Give me questions" after the answer that named a quiz.
_MORE_QUESTIONS = re.compile(
    r"^(?:(?:ok|okay|and|now|then|also|please|pls|can you|could you) )*(?:(?:give|show|get|find|list|send|i want|i need"
    r"|want|any|some|more)(?: me)? )*(?:some |more |a few |the )*"
    r"(?:important |practice |past |sample |model |expected )*(?:questions|qns)\b(?! \d)"
)
_PAST_QUESTIONS = re.compile(
    r"\b(?:pyqs?|past questions?|previous (?:year )?(?:questions?|papers?)|question papers?)\b"
)


_QUESTIONS = r"(?:questions|qns|pyqs?|problems)"
# "Questions for my os quiz" and "daa lab evaluation practice questions" are about the topics posted for it.
_FOR_WORK = re.compile(
    rf"\b{_QUESTIONS}\b.*\b(?:for|on|of|from|in|before)\b.*\b{_WORK}\b"
    rf"|\b{_WORK}(?: \d)?(?: (?:important|practice|previous|past|sample|model|expected|year))* {_QUESTIONS}\b"
    rf"|\bwhat(?: all)?(?: questions)? (?:can|will|could|might|may) (?:come|be asked)\b.*\b{_WORK}\b"
    rf"|\b{_WORK}\b.*\b(?:give|show|get|want|need|some)\b.*\b{_QUESTIONS}\b"
)
_ASKED_WITH = set(
    """answer answers appear ask asked best can come could expected exam few find get important imp may might model more
    most need old one ones paper papers past please pls possible practice practise previous problem problems pyq pyqs
    question questions qns repeated sample some solve top want will would year years""".split()
)
_LESSON = re.compile(r"\b(?:teach|explain|quiz me|important topics?)\b")
_BIG_EXAM = re.compile(r"\b(?:mid|end)[\s-]*(?:sem\w*|terms?)\b")


def _window(text: str, today: date) -> tuple[date, date, str] | None:
    monday = today - timedelta(today.weekday())
    if re.search(r"\bnext week\b", text):
        return monday + timedelta(7), monday + timedelta(13), "next week"
    if re.search(r"\bthis week\b|\bthe week\b|\bmy week\b", text):
        # On a weekend "this week" is the one that is about to start.
        ends = monday + timedelta(13 if today.weekday() >= 5 else 6)
        return today, ends, "this week" if today.weekday() < 5 else "in the coming week"
    if re.search(r"\b(?:this )?month\b", text):
        return today, today + timedelta(30), "in the next 30 days"
    if re.search(r"\bupcoming|any|list|all\b", text) and not _date_in(text, today):
        return None
    day = _date_in(text, today)
    return (day, day, f"on {_day(day)}") if day else None


def _evidence(update: ClassUpdate) -> Evidence:
    lines = [f"{_subject(update)}: {update.title}", f"For {class_name(update)}", f"Date: {_day(update.due_date)}"]
    if update.due_time:
        lines.append(f"Time: {update.due_time:%H:%M}")
    lines += [
        f"{name}: {value}"
        for name, value in (("Topics", update.topics), ("Venue", update.venue), ("Note", update.details))
        if value
    ]
    posted = f"{update.created_at.astimezone(INDIA):%d %B %Y}".lstrip("0")
    lines.append(f"{'Added by you' if update.only_for else f'Posted by {update.posted_name}'} on {posted}")
    name = "Added by you" if update.only_for else f"Class update by {update.posted_name}"
    return Evidence(update.id, name, 1, _subject(update), "\n".join(lines), PAGE, live=True)


def _subject(update: ClassUpdate) -> str:
    return update.course_name or "Your class"


async def asked_about(
    db: AsyncSession, user: CurrentUser, message: str, previous: dict[str, Any] | None, today: date
) -> Found | None:
    """ "Which evaluations are there this week?", "make a study plan" and the questions after them."""
    text = " ".join(message.lower().split())
    after = bool(previous and previous.get("tool") == "class_updates")
    student = user.role == "student"
    if student and (after or len(text) <= 300) and study_service.reports(text):
        if heard := await _heard(db, user, text, previous if after else None, today):
            return heard
    if student and _FOR_WORK.search(text) and not _LESSON.search(text) and not _names_another_class(text, user):
        if found := await _questions_for(db, user, text, today):
            return found
    progress = student and bool(_PROGRESS.search(text))
    plans = bool(_PLAN.search(text)) or (after and bool(re.search(r"\b(?:plan|prepare|schedule)\b", text)))
    if plans and not student:
        nothing = "Study plans are for students, from what is posted for their own class"
        return Found(missing=nothing, choices=["Which tests are there this week?"], final=True)
    papers = after and bool(_PAST_QUESTIONS.search(text) or _MORE_QUESTIONS.search(text))
    asks = bool(_ASKS.search(text)) and bool(_WHEN.search(text)) and not _NOT_MINE.search(text)
    follows = after and len(text.split()) <= 8 and bool(_FOLLOWS.search(text)) and not _NOT_MINE.search(text)
    if follows and set(re.findall(r"[a-z]+", text)) - _SAID_WITH_IT - _PLANNING:
        follows = await _own_course(db, user, text) is not None  # "What's for lunch today" is about something else.
    if _GONE.search(text) and _ASKS.search(text) and not (plans or papers or progress or after):
        if earlier := await _earlier(db, user, text, today):
            return earlier
    if not (plans or papers or asks or follows or progress):
        return None
    # A plan is made from posted dates. "Important topics for the end sem" and "teach me" are no plans.
    if _LESSON.search(text) or (_BIG_EXAM.search(text) and not re.search(r"\bplans?\b", text) and not after):
        return None
    if user.role == "student" and _names_another_class(text, user):
        return Found(missing="I can only show the updates of your own class", final=True)
    study_day = _STUDY_DAY.search(text) if plans else None
    window = _window(text, today) if study_day is None else None
    if window is None and after and previous and previous.get("starts"):
        window = date.fromisoformat(previous["starts"]), date.fromisoformat(previous["ends"]), previous["said"]
    starts, ends, said = window or (today, today + timedelta(60), "coming up")
    rows = await _upcoming(db, user, max(starts, today), ends)
    if user.role != "student":
        rows = _of_named_class(text, rows)
    ahead_only = bool(plans or papers or progress or said == "coming up")
    over = [row for row in rows if ahead_only and _is_over(row)]
    rows = [row for row in rows if row not in over]
    course = (previous or {}).get("course") if after and window is None else None
    named = _courses_named(text, rows)
    gone = "" if named or course else next(iter(_courses_named(text, over)), "")
    if named or course:
        wanted = named or {str(course)}
        rows = [row for row in rows if row.course_name in wanted]
        course = next(iter(named)) if len(named) == 1 else course
    exams = await official_exams(db, user, max(starts, today), ends) if not named and user.role == "student" else []
    if gone and asks and not (plans or progress or papers):
        return await _of_course(db, user, gone, rows, exams, said, today)  # Its test was today.
    if asks and not (named or course or plans or progress or papers) and _MATHS.search(text):
        nothing = f"Nothing is posted for a mathematics course{'' if said == 'coming up' else f' {said}'}"
        if not rows and not exams:
            return Found(missing=nothing, final=True, noted={"tool": "class_updates"})
        found = _list(rows, exams, said, user)
        found.direct, found.noted = f"{nothing}. {found.direct}", {"tool": "class_updates"}
        return found
    if asks and not (named or course or plans or progress or papers):
        # "When is my DE quiz", which was yesterday.
        other = await _own_course(db, user, text)
        if other and all(row.course_name != other for row in rows):
            return await _of_course(db, user, other, rows, exams, said, today)
    noted = {"tool": "class_updates", "starts": str(starts), "ends": str(ends), "said": said, "course": course}
    noted = {key: value for key, value in noted.items() if value}
    if not rows and not exams:
        if progress and not after:
            return None
        if not (plans or after or window or _OWN.search(text)):
            return None  # "Is there a last date for the submission" may be about a document.
        if plans and not after and not asks:
            nothing = f"No evaluation or assignment is posted for your class {said}, so there is nothing to plan around"
        else:
            nothing = f"Nothing is posted for {_audience(text, user)} {said}"
        if re.search(r"(?<!do )(?<!did )\b(?:i|we) (?:have|got|hav|hv)\b", text) and not after and not plans:
            # They know of it already, so what helps is its topics.
            asks_back = f"{nothing}, so I don't know its topics. Which subject and topics is it on? "
            return Found(ask=asks_back + "Then I can teach them, quiz you, or show past exam questions.", noted=noted)
        needs = f". {NO_SECTION.rstrip('.')}" if user.role == "student" and not user.section else ""
        return Found(missing=nothing + needs, final=True, noted=noted)
    if papers:
        about = study_service.narrowed(text, await _tasks(db, user, rows, []))
        if about is None:
            return None  # A topic that nobody posted: all papers are searched for it.
        found = await study_service.past_questions(db, user, about)
    elif progress or plans:
        tasks = await _tasks(db, user, rows, exams)
        if not tasks:
            found = _list(rows, [], said, user)
        elif progress:
            found = await study_service.progress(db, user, tasks)
        else:
            later = study_day and "tomorrow" in study_day[0]
            only = (today + timedelta(1) if later else today) if study_day else None
            found = await study_service.plan(db, user, tasks, today, only)
    else:
        found = _narrowed(text, rows, exams, said, user, today)
    found.noted = noted
    if user.role == "student" and not user.section:
        found.direct = f"{found.direct}\n\n{NO_SECTION}"
    return found


async def _questions_for(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Questions for my os quiz tomorrow": past questions on what was posted for it, or None when nothing was."""
    rows = [row for row in await _ahead(db, user, today) if row.kind == "evaluation"]
    kind = next((title for _, words, title in _KIND_ASKED if re.search(rf"\b(?:{words})\b", text)), None)
    rows = [row for row in rows if kind is None or re.search(kind, row.title.lower())]
    left = [word for word in re.findall(r"[a-z0-9]+", text) if word not in _SAID_WITH_IT | _ASKED_WITH]
    if left:
        having = [(row.course_name, row.course_code) for row in rows if row.course_name]
        named = {name for name, code in having if _mentions(text, name, code)}
        named = named or _named_by_a_word(text, {name for name, _ in having})
        rows = [row for row in rows if row.course_name in named][:1]
    elif window := _window(text, today):
        rows = [row for row in rows if window[0] <= row.due_date <= window[1]]
    else:
        rows = rows[:1]
    if not rows:
        return None
    found = await study_service.past_questions(db, user, await _tasks(db, user, rows, []), named=True)
    noted = {"tool": "class_updates", "starts": str(today), "ends": str(rows[-1].due_date), "said": "coming up"}
    found.noted = noted | ({"course": rows[0].course_name} if len(rows) == 1 and rows[0].course_name else {})
    return found


def _narrowed(
    text: str, rows: list[ClassUpdate], exams: list[Exam], said: str, user: CurrentUser, today: date
) -> Found:
    """Only the quizzes when a quiz is asked for, and only the first one for "my next test"."""
    left = today if _DAYS_LEFT.search(text) else None
    kind = next(((name, title) for name, words, title in _KIND_ASKED if re.search(rf"\b(?:{words})\b", text)), None)
    if kind:
        fitting = [row for row in rows if re.search(kind[1], row.title.lower())]
        if not fitting:
            article = "an" if kind[0][0] in "aeiou" else "a"
            found = _list(rows, exams, said, user, left)
            when = "" if said == "coming up" else f" {said}"
            found.direct = f"Nobody posted {article} {kind[0]} for your class{when}. {found.direct}"
            return found
        rows, exams = fitting, []
    if _ASKS_WHERE.search(text) and rows and not any(row.venue for row in rows):
        found = _list(rows, exams, said, user, left)
        found.direct = f"{found.direct}\n\n{'The post doesn' if len(rows) == 1 else 'The posts don'}'t name the room."
        return found
    if _JUST_NEXT.search(text):
        first = min([row.due_date for row in rows] + [item.exam_date for item, _ in exams])
        rows = [row for row in rows if row.due_date == first]
        exams = [pair for pair in exams if pair[0].exam_date == first]
    return _list(rows, exams, said, user, left)


async def _own_course(db: AsyncSession, user: CurrentUser, text: str) -> str | None:
    """The course of the reader's programme that the message names, when it names one."""
    words = [word for word in re.findall(r"[a-z0-9]+", text) if word not in _SAID_WITH_IT]
    if not words or not user.department_code:
        return None
    course = await _course(db, user, user.department_code, user.batch_year, " ".join(words))
    return course.course_name if course else None


_GONE = re.compile(
    r"\b(?:were|was|did|had|happened|over|finished|completed|conducted|yesterday|missed|last (?:week|month))\b"
)


async def _earlier(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Which tests are over" and "was there a quiz yesterday"."""
    monday, yesterday = today - timedelta(today.weekday()), today - timedelta(1)
    if re.search(r"\byesterday\b", text):
        starts, ends, said = yesterday, yesterday, "yesterday"
    elif re.search(r"\blast week\b", text):
        starts, ends, said = monday - timedelta(7), monday - timedelta(1), "last week"
    elif re.search(r"\bthis week\b", text):
        starts, ends, said = monday, today, "this week so far"
    elif re.search(r"\b(?:today|tomorrow|next|coming)\b", text) or _date_in(text, today):
        return None
    else:
        starts, ends, said = today - timedelta(_PAST_DAYS), today, "in the last three weeks"
    held = [row for row in await _upcoming(db, user, starts, ends) if row.due_date < today or _is_over(row)]
    held = _of_named_class(text, held) if user.role != "student" else held
    if named := _courses_named(text, held):
        held = [row for row in held if row.course_name in named]
    elif still := _courses_named(text, coming := await _ahead(db, user, today)):
        found = _list([row for row in coming if row.course_name in still], [], "coming up", user)
        found.direct = (
            f"No, that is still ahead.\n\n{found.direct}" if re.match(r"(?:is|are)\b", text) else found.direct
        )
        found.noted = {"tool": "class_updates"}
        return found
    elif set(re.findall(r"[a-z]+", text)) - _SAID_WITH_IT - _WITH_THE_PAST:
        return None  # A course without a test in these days, or something else.
    if not held:
        return Found(missing=f"Nothing was posted for {_audience(text, user)} {said}", final=True)
    found = _list(held, [], said, user)
    opening = f"These are over for {_audience(text, user)}, {said}:" if len(held) > 1 else "This one is over:"
    lines = [line.replace(" (over)", "") for line in (found.direct or "").splitlines() if line.startswith("- ")]
    return Found(found.evidence, direct="\n".join([opening, "", *lines]), noted={"tool": "class_updates"})


_WITH_THE_PAST = set(
    """were was did had happened over finished completed conducted yesterday missed last week month so far already
    past just recently they them all done maths math mathematics""".split()
)


async def _of_course(
    db: AsyncSession,
    user: CurrentUser,
    course: str,
    rows: list[ClassUpdate],
    exams: list[Exam],
    said: str,
    today: date,
) -> Found:
    """Nothing is ahead for the course: when its last one was, and what else is coming."""
    earlier = await db.scalars(
        select(ClassUpdate)
        .where(
            visible_to(user),
            ClassUpdate.course_name == course,
            ClassUpdate.due_date.between(today - timedelta(_PAST_DAYS), today),
        )
        .order_by(ClassUpdate.due_date.desc())
        .limit(5)
    )
    last = next((row for row in earlier if row.due_date < today or _is_over(row)), None)
    later = _list(rows, exams, said, user) if rows or exams else None
    noted = {"tool": "class_updates"}
    if last is None:
        if later is None:
            return Found(missing=f"Nothing is posted for {course}", final=True, noted=noted)
        later.direct, later.noted = f"Nothing is posted for {course}. {later.direct}", noted
        return later
    clock = f", {last.due_time:%H:%M}" if last.due_time else ""
    when = "today" if last.due_date == today else f"on {_day(last.due_date)}"
    was = f"**{course}, {last.title}** was {when}{clock}. Nothing later is posted for it. [1]"
    evidence = [_evidence(last)]
    if later is None:
        return Found(evidence, direct=was, noted=noted)
    return Found([*evidence, *later.evidence], direct=f"{was}\n\n{shifted(later.direct or '', 1)}", noted=noted)


async def dated(
    db: AsyncSession, user: CurrentUser, phrase: str, today: date
) -> tuple[str, date, time | None, Evidence] | None:
    """The evaluation that a few words such as "os quiz" or "daa lab eval" stand for, the next one of its kind."""
    if not re.search(rf"\b{_WORK}\b", phrase):
        return None
    rows = await _ahead(db, user, today)
    kind = next((title for _, words, title in _KIND_ASKED if re.search(rf"\b(?:{words})\b", phrase)), None)
    rows = [row for row in rows if kind is None or re.search(kind, row.title.lower())]
    left = {word for word in re.findall(r"[a-z]{2,}", phrase) if word not in _SAID_WITH_IT and word != "lab"}
    if left:
        named = {
            row.course_name for row in rows if row.course_name and _mentions(phrase, row.course_name, row.course_code)
        }
        named = named or _named_by_a_word(phrase, {row.course_name for row in rows if row.course_name})
        rows = [row for row in rows if row.course_name in named]
    if not rows:
        return None
    first = rows[0]
    return f"{_subject(first)}, {first.title}", first.due_date, first.due_time, _evidence(first)


async def on_day(db: AsyncSession, user: CurrentUser, day: date) -> tuple[list[str], list[Evidence]]:
    """What is posted for one day, as the lines of a list."""
    rows = await _upcoming(db, user, day, day)
    found = _list(rows, await official_exams(db, user, day, day), "", user)
    lines = [line for line in (found.direct or "").splitlines() if line.startswith("- ")]
    return [
        re.sub(r"^- \*\*[^*]+\*\*(?:, (\d\d:\d\d))?: ", lambda at: f"- {at[1]}, " if at[1] else "- ", line)
        for line in lines
    ], found.evidence


async def between(db: AsyncSession, user: CurrentUser, starts: date, ends: date) -> tuple[list[str], list[Evidence]]:
    """What is posted for some days, exams included, as the lines of a list."""
    found = _list(
        await _upcoming(db, user, starts, ends),
        await official_exams(db, user, starts, ends) if user.role == "student" else [],
        "",
        user,
    )
    return [line for line in (found.direct or "").splitlines() if line.startswith("- ")], found.evidence


async def ahead(
    db: AsyncSession, user: CurrentUser, today: date
) -> list[tuple[study_service.Task, ClassUpdate | None]]:
    """All evaluations, assignments and official exams of the next weeks, with the update that announced each."""
    ends = today + timedelta(DAYS_AHEAD)
    rows = await _ahead(db, user, today)
    tasks = await _tasks(db, user, rows, await official_exams(db, user, today, ends))
    announced = {str(row.id): row for row in rows}
    return [(task, announced.get(task.key)) for task in tasks]


async def _tasks(
    db: AsyncSession, user: CurrentUser, rows: list[ClassUpdate], exams: list[Exam]
) -> list[study_service.Task]:
    """What there is to study for, the next one first."""
    work = [row for row in rows if row.kind in ("evaluation", "assignment")]
    tasks = [await study_service.task_from(db, user, row, _evidence(row)) for row in work]
    tasks += [await study_service.exam_task(db, user, item, _exam_evidence(item, document)) for item, document in exams]
    return sorted(tasks, key=lambda task: task.due)


async def _heard(
    db: AsyncSession, user: CurrentUser, text: str, previous: dict[str, Any] | None, today: date
) -> Found | None:
    """ "I finished normalization but not joins": writes it down and plans the rest again."""
    window = (today, today + timedelta(60), "coming up")
    rows = await _ahead(db, user, today)
    tasks = await _tasks(db, user, rows, await official_exams(db, user, today, window[1]))
    if not tasks:
        return None
    said = await study_service.told(db, user, text, tasks, today)
    if said is None:
        if previous is None and (len(text.split()) > 6 or _NO_TOPIC.search(text)):
            return None
        open_topics = [f"I finished {part.name}" for task in tasks for part in task.open]
        ask = "That isn't a topic of the tests posted for your class. Which one did you finish?"
        return Found(ask=ask, choices=open_topics[:4], noted=previous or {"tool": "class_updates"})
    if previous and previous.get("ends"):
        ends = date.fromisoformat(previous["ends"])
        shown = [task for task in tasks if task.due <= ends]
        window = (today, ends, previous["said"]) if shown else window
        tasks = shown or tasks
    found = await study_service.plan(db, user, tasks, today, first=said)
    found.noted = {"tool": "class_updates", "starts": str(window[0]), "ends": str(window[1]), "said": window[2]}
    return found


_MATHS = re.compile(r"\bmath(?:s|ematics)?\b")


def _courses_named(text: str, rows: list[ClassUpdate]) -> set[str]:
    """The courses of some updates that a message names: in full, by their initials, by one word, or as "maths"."""
    names = {row.course_name: row.course_code for row in rows if row.course_name}
    named = {name for name, code in names.items() if _mentions(text, name, code)}
    named = named or _named_by_a_word(text, set(names))
    if not named and _MATHS.search(text):
        named = {name for name, code in names.items() if re.match(r"\d\dMAT", code or "")}
    return named


def _is_over(update: ClassUpdate) -> bool:
    """A test of today that began two hours ago, or a submission whose time has passed."""
    now = datetime.now(INDIA)
    if update.due_time is None or update.due_date != now.date():
        return False
    lasts = timedelta(hours=2 if update.kind == "evaluation" else 0)
    return now > datetime.combine(update.due_date, update.due_time, INDIA) + lasts


async def _ahead(db: AsyncSession, user: CurrentUser, today: date) -> list[ClassUpdate]:
    """What is still to come in the next weeks."""
    return [row for row in await _upcoming(db, user, today, today + timedelta(DAYS_AHEAD)) if not _is_over(row)]


async def _upcoming(db: AsyncSession, user: CurrentUser, starts: date, ends: date) -> list[ClassUpdate]:
    rows = await db.scalars(
        select(ClassUpdate)
        .where(visible_to(user), ClassUpdate.due_date.between(starts, ends))
        .order_by(ClassUpdate.due_date, ClassUpdate.due_time.nulls_last(), ClassUpdate.id)
        .limit(MOST_IN_CHAT)
    )
    return list(rows)


def _class_in(text: str) -> tuple[str | None, str | None]:
    """The programme and the section of "cse b"."""
    found = quick_plan.PROGRAMME.search(text)
    section = (found[2] if found else None) or next((s[1] or s[2] for s in quick_plan.SECTION.finditer(text)), None)
    return quick_plan.NAMES[found[1]] if found else None, section.upper() if section else None


def _audience(text: str, user: CurrentUser) -> str:
    if user.role == "student":
        return "your class"
    return " ".join(filter(None, _class_in(text))) or "the classes you can see"


def _of_named_class(text: str, rows: list[ClassUpdate]) -> list[ClassUpdate]:
    """ "What is posted for cse b", asked by a teacher who sees the updates of several classes."""
    programme, section = _class_in(text)
    rows = [row for row in rows if programme in (None, row.department_code)]
    return [row for row in rows if row.section in (None, section)] if section else rows


def _names_another_class(text: str, user: CurrentUser) -> bool:
    found = quick_plan.PROGRAMME.search(text)
    if found and quick_plan.NAMES[found[1]] != user.department_code:
        return True
    section = (found[2] if found else None) or next((s[1] or s[2] for s in quick_plan.SECTION.finditer(text)), None)
    return bool(section and user.section and section.upper() != user.section)


def _mentions(text: str, name: str, code: str | None) -> bool:
    if code and code.lower() in text.replace(" ", ""):
        return True
    return name.lower() in text or bool(initials(name) & set(re.findall(r"[a-z]+", text)))


_COMMON = set(
    "design analysis management systems system introduction techniques computer science engineering advanced theory"
    " applied fundamentals principles basic class project study plan week test work software programming".split()
)


def _named_by_a_word(text: str, names: set[str]) -> set[str]:
    """ "The digital quiz" is about Digital Electronics when no other course of the list has that word."""
    said = set(re.findall(r"[a-z]{4,}", text)) - _COMMON
    words = {name: set(re.findall(r"[a-z]{4,}", name.lower())) for name in names}
    found = {word: [name for name in names if word in words[name]] for word in said}
    return {having[0] for having in found.values() if len(having) == 1}


async def official_exams(db: AsyncSession, user: CurrentUser, starts: date, ends: date) -> list[Exam]:
    """The exams of the printed schedules in the same days, so that a plan does not miss them."""
    if not user.department_code or not user.batch_year:
        return []
    rows = await db.execute(
        select(ExamEntry, Document)
        .join(Document, Document.id == ExamEntry.document_id)
        .where(
            reader_scope(user),
            ExamEntry.batch_year == user.batch_year,
            ExamEntry.programmes.contains([user.department_code]),
            ExamEntry.exam_type != "missed_midterm",
            ExamEntry.exam_date.between(starts, ends),
        )
        .order_by(ExamEntry.exam_date)
        .limit(MOST_IN_CHAT)
    )
    return [row._tuple() for row in rows]


def _exam_evidence(item: ExamEntry, document: Document) -> Evidence:
    text = f"{item.course}\nDate: {_day(item.exam_date)}\n{item.session}"
    return evidence_from(document, item.page_number, "Exam schedule", text)


def _list(
    rows: list[ClassUpdate], exams: list[Exam], said: str, user: CurrentUser, left_from: date | None = None
) -> Found:
    evidence, lines = [], []

    def away(day: date) -> str:
        """How long it still is, when that was asked."""
        if left_from is None:
            return ""
        days = (day - left_from).days
        return {0: " (today)", 1: " (tomorrow)"}.get(days, f" (in {days} days)")

    for update in rows:
        evidence.append(_evidence(update))
        clock = f", {update.due_time:%H:%M}" if update.due_time else ""
        clock += " (over)" if _is_over(update) else ""
        line = f"- **{_day(update.due_date)}**{clock}{away(update.due_date)}: "
        line += f"**{update.course_name}**, {update.title}" if update.course_name else update.title
        if user.role != "student":
            line += f" ({class_name(update)})"
        if update.topics:
            line += f". Topics: {update.topics}"
        if update.venue:
            line += f". Venue: {update.venue}"
        lines.append(f"{line} [{len(evidence)}]")
    for item, document in exams:
        evidence.append(_exam_evidence(item, document))
        lines.append(f"- **{_day(item.exam_date)}**{away(item.exam_date)}: exam, {item.course} [{len(evidence)}]")
    whose = "your class" if user.role == "student" else "the classes you can see"
    title = f"This is {'coming up' if said == 'coming up' else 'posted'} for {whose}"
    title += ":" if said == "coming up" else f" {said}:"
    can_plan = user.role == "student" and any(row.kind in ("evaluation", "assignment") for row in rows)
    return Found(
        evidence, direct=f"{title}\n\n" + "\n".join(lines), choices=["Make a study plan for it"] if can_plan else []
    )
