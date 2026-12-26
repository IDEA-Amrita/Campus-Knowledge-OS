from datetime import time
from uuid import UUID

from pydantic import BaseModel

from app.schemas.common import Envelope


class ClassChoice(BaseModel):
    degree: str
    programme: str
    semester: int
    section: str


class TimetableChoices(Envelope):
    classes: list[ClassChoice]
    teachers: list[str]


class Slot(BaseModel):
    number: int | None  # Breaks have none.
    starts: time
    ends: time


class Lesson(BaseModel):
    weekday: int  # Sunday is 0.
    starts: time
    ends: time
    title: str
    course_code: str | None
    room: str | None
    is_lab: bool
    # Who teaches it, or for a teacher's week which classes sit in it.
    who: str | None
    assists: bool = False


class WeekView(Envelope):
    title: str
    academic_year: str | None
    slots: list[Slot]
    lessons: list[Lesson]
    # The printed sheet. A teacher's week comes from several, so it has none.
    document_id: UUID | None = None
    source_url: str | None = None
    advisors: list[str] = []
