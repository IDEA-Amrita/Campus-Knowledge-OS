from datetime import date, datetime, time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.common import Envelope

UpdateKind = Literal["evaluation", "assignment", "class_change", "other"]
SECTION = r"^[A-Z]$"


class ClassName(BaseModel):
    """One class. Without a section it is the whole batch."""

    department_code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Z0-9-]+$")
    batch_year: int = Field(ge=2010, le=2100)
    section: str | None = Field(default=None, pattern=SECTION)


class PostRequest(ClassName):
    model_config = ConfigDict(extra="forbid")

    kind: UpdateKind
    title: str = Field(min_length=3, max_length=200)
    course: str | None = Field(default=None, max_length=255)
    topics: str | None = Field(default=None, max_length=1000)
    due_date: date
    due_time: time | None = None
    venue: str | None = Field(default=None, max_length=100)
    details: str | None = Field(default=None, max_length=1000)
    # Only for the student who adds it. The class is then their own, whatever is sent.
    private: bool = False

    @field_validator("title", "course", "topics", "venue", "details", mode="before")
    @classmethod
    def tidy(cls, value: object) -> object:
        return (" ".join(value.split()) or None) if isinstance(value, str) else value


class LineRequest(BaseModel):
    text: str = Field(min_length=3, max_length=1000)


class Draft(Envelope):
    """What was understood from one typed line. Its writer checks it before it is posted."""

    kind: UpdateKind
    title: str
    course: str | None = None
    topics: str | None = None
    due_date: date | None = None
    due_time: time | None = None
    venue: str | None = None
    department_code: str | None = None
    batch_year: int | None = None
    section: str | None = None


class TopicItem(BaseModel):
    """A topic to study, and whether this student has ticked it. Nobody else sees the ticks."""

    name: str
    covers: list[str]
    done: bool


class TopicTick(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    done: bool


class UpdateItem(ClassName):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: UpdateKind
    title: str
    course_code: str | None
    course_name: str | None
    topics: str | None
    due_date: date
    due_time: time | None
    venue: str | None
    details: str | None
    posted_name: str
    created_at: datetime
    can_edit: bool = False
    private: bool = False
    study: list[TopicItem] = []


class UpdateList(Envelope):
    items: list[UpdateItem]
    # A student without a section only sees what is for the whole batch.
    needs_section: bool


class ClassOption(BaseModel):
    department_code: str
    batch_year: int
    semester: int
    sections: list[str]


class PostingChoices(Envelope):
    can_post: bool
    can_appoint: bool
    classes: list[ClassOption]


class RepRequest(BaseModel):
    email: EmailStr
    section: str = Field(pattern=SECTION)


class RepItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    full_name: str
    email: str
    batch_year: int | None
    section: str | None


class RepList(Envelope):
    items: list[RepItem]
