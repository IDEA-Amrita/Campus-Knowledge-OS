import re
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import Envelope

Weekday = Literal["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]


class Lookup(BaseModel):
    """One thing to look up. Fields that the question does not settle stay null."""

    tool: Literal["timetable", "exams", "courses", "notices", "papers", "search"]
    degree: str | None = Field(default=None, description="BTech, MTech, BSc, MSc or IMSc when stated")
    programme: str | None = Field(default=None, description="Programme code or name, such as CSE")
    section: str | None = Field(default=None, description="One letter, such as B")
    semester: int | None = None
    batch_year: int | None = Field(default=None, description="Year of admission")
    regulation_year: int | None = None
    course: str | None = Field(default=None, description="Course code, or the full course name")
    course_type: Literal["core", "PE", "NPE"] | None = None
    weekdays: list[Weekday] = Field(default_factory=list)
    labs_only: bool = False
    exam_type: Literal["midterm", "end_semester", "missed_midterm"] | None = None
    about: (
        Literal[
            "prerequisites",
            "syllabus",
            "textbooks",
            "objectives",
            "outcomes",
            "evaluation",
            "faculty",
            "contact",
            "total_credits",
        ]
        | None
    ) = Field(
        default=None,
        description="What is asked about a course; faculty and contact go with the timetable tool, "
        "total_credits is the credits of a whole degree",
    )
    teacher: str | None = Field(default=None, description="A teacher whose own classes or free hours are asked about")
    topic: str | None = Field(default=None, description="A topic, when asked which courses teach it")
    paper_year: int | None = Field(default=None, description="Year of a question paper, when one is named")
    unit: int | None = Field(default=None, description="Unit number of a syllabus, when one is named")
    free: bool = Field(default=False, description="Asks when there is no class")
    all_sections: bool = Field(default=False, description="Asks which sections, instead of about one section")
    slot: int | None = Field(default=None, description="Slot number, when one is named")
    after: str | None = Field(default=None, description="Only classes after this time, as 24-hour HH:MM")
    at: str | None = Field(default=None, description="The class or free time at one moment, as 24-hour HH:MM")
    before: str | None = Field(default=None, description="Only classes before this time, as 24-hour HH:MM")
    query: str | None = Field(default=None, description="Search words, for the search tool")
    area: Literal["curriculum", "campus", "notices"] | None = None

    @field_validator("after", "at", "before", mode="before")
    @classmethod
    def clock(cls, value: Any) -> str | None:
        found = re.match(r"\s*(\d{1,2})(?:[:.](\d{2}))?", str(value or ""))
        if not found or int(found[1]) > 23 or int(found[2] or 0) > 59:
            return None
        # Classes run from 8 to 18:15, so 2:00 is in the afternoon.
        return f"{int(found[1]) + (12 if int(found[1]) < 8 else 0):02}:{found[2] or '00'}"

    @field_validator("weekdays", "labs_only", "free", "all_sections", mode="before")
    @classmethod
    def null_is_unset(cls, value: Any, info: Any) -> Any:
        """Some models write null for every field they leave out."""
        return value if value is not None else [] if info.field_name == "weekdays" else False


class Plan(BaseModel):
    question: str = Field(description="The newest question, complete on its own")
    reply: str | None = Field(default=None, description="Only for greetings, thanks and off-topic messages")
    lookups: list[Lookup] = Field(default_factory=list)
    needs_reasoning: bool = Field(default=True, description="False when listing what the lookup returns is the answer")

    @field_validator("needs_reasoning", mode="before")
    @classmethod
    def null_is_true(cls, value: Any) -> Any:
        return True if value is None else value

    @field_validator("lookups", mode="before")
    @classmethod
    def null_is_empty(cls, value: Any) -> Any:
        return value or []


class Review(BaseModel):
    """What a second model says about a worked solution."""

    steps_checked: str = ""
    mistakes: list[str]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None


class Citation(BaseModel):
    number: int
    document_id: UUID
    document_name: str
    page: int
    section: str | None
    excerpt: str
    source_url: str | None
    verified: bool = True
    # Read from a website just now. It opens there, because no page of it is stored.
    live: bool = False


class Answer(BaseModel):
    """The evidence response of the API contract, plus follow-up choices."""

    answer: str | None
    abstained: bool = False
    # The documents do not state what was asked. The answer says so and gives the closest facts they do state.
    partial: bool = False
    abstention_reason: str | None = None
    intent: str
    citations: list[Citation] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] | None = None
    suggestions: list[str] = Field(default_factory=list)
    lookups: list[dict[str, Any]] = Field(default_factory=list)
    # The past questions that are listed, in their order, for "answer the second one".
    questions: list[str] = Field(default_factory=list)


class ChatResponse(Answer, Envelope):
    conversation_id: UUID
    message_id: UUID


class ConversationItem(BaseModel):
    id: UUID
    title: str
    updated_at: datetime


class ConversationList(Envelope):
    items: list[ConversationItem]


class MessageItem(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    evidence: dict[str, Any] | None
    created_at: datetime


class ConversationDetail(Envelope):
    id: UUID
    title: str
    messages: list[MessageItem]
