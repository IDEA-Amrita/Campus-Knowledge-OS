"""The weekly timetables as a grid: of one class, or of one teacher across all classes."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models import Document, TimetableEntry
from app.schemas.auth import CurrentUser
from app.schemas.timetable import ClassChoice, Lesson, Slot, TimetableChoices, WeekView
from app.services.rbac import reader_scope
from app.services.teacher_service import everyone

MISSING = AppError(404, "NOT_FOUND", "That timetable doesn't exist or isn't for your account")


def _slots(documents: list[Document]) -> list[Slot]:
    details = [document.metadata_json.get("extraction") or {} for document in documents]
    found: list[dict[str, Any]] = next((item["slots"] for item in details if item.get("slots")), [])
    return [Slot.model_validate(slot) for slot in found]


async def choices(db: AsyncSession, user: CurrentUser, request_id: str) -> TimetableChoices:
    entry = TimetableEntry
    columns = (entry.degree, entry.department_code, entry.semester, entry.section)
    rows = await db.execute(
        select(*columns)
        .join(Document, Document.id == entry.document_id)
        .where(reader_scope(user))
        .distinct()
        .order_by(*columns)
    )
    classes = [ClassChoice(degree=a, programme=b, semester=c, section=d) for a, b, c, d in rows]
    # Sorted by the name itself, whatever title is in front of it.
    people = sorted(await everyone(db, user), key=lambda person: sorted(person.words))
    return TimetableChoices(classes=classes, teachers=[person.name for person in people], request_id=request_id)


async def of_class(db: AsyncSession, user: CurrentUser, wanted: ClassChoice, request_id: str) -> WeekView:
    entry = TimetableEntry
    rows = (
        await db.execute(
            select(entry, Document)
            .join(Document, Document.id == entry.document_id)
            .where(
                reader_scope(user),
                entry.degree == wanted.degree,
                entry.department_code == wanted.programme,
                entry.semester == wanted.semester,
                entry.section == wanted.section,
            )
            .order_by(entry.weekday, entry.starts_at)
        )
    ).all()
    if not rows:
        raise MISSING
    document = rows[0][1]
    advisors = (document.metadata_json.get("extraction") or {}).get("advisors") or {}
    return WeekView(
        title=f"{wanted.programme} {wanted.section}, semester {wanted.semester}",
        academic_year=rows[0][0].academic_year,
        slots=_slots([document]),
        lessons=[_lesson(item, "; ".join(filter(None, [item.faculty, item.helpers]))) for item, _ in rows],
        document_id=document.id,
        source_url=document.source_url,
        advisors=advisors.get("names") or [],
        request_id=request_id,
    )


async def of_teacher(db: AsyncSession, user: CurrentUser, name: str, request_id: str) -> WeekView:
    person = next((person for person in await everyone(db, user) if person.name == name), None)
    if person is None:
        raise MISSING
    together: dict[tuple[Any, ...], Lesson] = {}
    for item, _, assists in person.classes:
        sits = f"{item.department_code} {item.section}, sem {item.semester}"
        key = (item.weekday, item.starts_at, item.ends_at, item.course_code or item.title, assists)
        if key in together:
            together[key].who = f"{together[key].who}; {sits}"
        else:
            together[key] = _lesson(item, sits, assists)
    return WeekView(
        title=person.name,
        academic_year=person.classes[0][0].academic_year,
        slots=_slots([document for _, document, _ in person.classes]),
        lessons=list(together.values()),
        request_id=request_id,
    )


def _lesson(item: TimetableEntry, who: str, assists: bool = False) -> Lesson:
    return Lesson(
        weekday=item.weekday,
        starts=item.starts_at,
        ends=item.ends_at,
        title=item.title,
        course_code=item.course_code,
        room=item.room,
        is_lab=item.is_lab,
        who=who or None,
        assists=assists,
    )
