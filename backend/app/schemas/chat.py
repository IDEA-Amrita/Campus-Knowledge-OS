import re
from datetime import datetime
from typing import Any, ClassVar, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import Envelope

Weekday = Literal["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]


class Lookup(BaseModel):
    """One thing to look up. Fields that the question does not settle stay null."""

    tool: Literal["timetable", "exams", "courses", "notices", "papers", "tutor", "search"]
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
            "important_topics",
            "by_unit",
        ]
        | None
    ) = Field(
        default=None,
        description="What is asked about a course; faculty and contact go with the timetable tool, "
        "total_credits is the credits of a whole degree; important_topics and by_unit go with the papers tool",
    )
    teacher: str | None = Field(default=None, description="A teacher whose own classes or free hours are asked about")
    topic: str | None = Field(default=None, description="The topic itself, without words such as teach or explain")
    paper_year: int | None = Field(default=None, description="Year of a question paper, when one is named")
    marks: int | None = Field(default=None, description="Marks of the past questions, when named")
    unit: int | None = Field(default=None, description="Unit number of a syllabus, when one is named")
    free: bool = Field(default=False, description="Asks when there is no class")
    all_sections: bool = Field(default=False, description="Asks which sections, instead of about one section")
    slot: int | None = Field(default=None, description="Slot number, when one is named")
    after: str | None = Field(default=None, description="Only classes after this time, as 24-hour HH:MM")
    at: str | None = Field(default=None, description="The class or free time at one moment, as 24-hour HH:MM")
    before: str | None = Field(default=None, description="Only classes before this time, as 24-hour HH:MM")
    query: str | None = Field(default=None, description="Search words, for the search tool")
    area: Literal["curriculum", "campus", "notices"] | None = None

    @model_validator(mode="before")
    @classmethod
    def forgive(cls, values: Any) -> Any:
        """A model that writes "about": "normalization" still understood the question, so only that field goes."""
        if not isinstance(values, dict):
            return values
        kept = dict(values)
        for name in ("about", "course_type", "exam_type", "area"):
            allowed = [value for kind in get_args(cls.model_fields[name].annotation) for value in get_args(kind)]
            if kept.get(name) not in allowed:
                kept.pop(name, None)
        for name in ("semester", "batch_year", "regulation_year", "paper_year", "unit", "marks", "slot"):
            number = re.search(r"\d+", str(kept.get(name) or ""))
            kept[name] = int(number[0]) if number else None
        if isinstance(kept.get("weekdays"), list):
            days = [str(day).lower() for day in kept["weekdays"]]
            kept["weekdays"] = [day for day in days if day in get_args(Weekday)]
        if kept.get("about") in ("important_topics", "by_unit"):
            kept["tool"] = "papers"
        return kept

    @field_validator("after", "at", "before", mode="before")
    @classmethod
    def clock(cls, value: Any) -> str | None:
        found = re.match(r"\s*(\d{1,2})(?:[:.](\d{2}))?\s*([ap])?", str(value or "").lower())
        if not found or int(found[1]) > 23 or int(found[2] or 0) > 59:
            return None
        hour = int(found[1])
        if found[3] and hour <= 12:
            hour = hour % 12 + (12 if found[3] == "p" else 0)
        elif hour < 8:  # Classes run from 8 to 18:15, so 2:00 is in the afternoon.
            hour += 12
        return f"{hour:02}:{found[2] or '00'}"

    @field_validator("weekdays", "labs_only", "free", "all_sections", mode="before")
    @classmethod
    def null_is_unset(cls, value: Any, info: Any) -> Any:
        """Some models write null for every field they leave out."""
        return value if value is not None else [] if info.field_name == "weekdays" else False


class Plan(BaseModel):
    LONGEST_REPLY: ClassVar[int] = 900  # Groq counts this against the free allowance of a minute.

    question: str = Field(description="The newest question, complete on its own")
    reply: str | None = Field(default=None, description="Only for greetings, thanks and off-topic messages")
    off_topic: bool = Field(default=False, description="Nothing to do with studies, students or the university")
    lookups: list[Lookup] = Field(default_factory=list)
    needs_reasoning: bool = Field(default=True, description="False when listing what the lookup returns is the answer")

    @field_validator("needs_reasoning", mode="before")
    @classmethod
    def null_is_true(cls, value: Any) -> Any:
        return True if value is None else value

    @field_validator("off_topic", mode="before")
    @classmethod
    def null_is_false(cls, value: Any) -> Any:
        return bool(value)

    @field_validator("lookups", mode="before")
    @classmethod
    def null_is_empty(cls, value: Any) -> Any:
        return value or []

    @model_validator(mode="after")
    def says_something(self) -> "Plan":
        """An empty plan is a failed one, so the next model is asked."""
        if not self.lookups and not (self.reply or "").strip():
            raise ValueError("neither a lookup nor a reply")
        return self


class Review(BaseModel):
    """What a second model says about a worked solution."""

    steps_checked: str = ""
    mistakes: list[str]


class Position(BaseModel):
    """Where the reader's device is. It is used for one answer and is neither stored nor logged."""

    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    # The device's own estimate in metres.
    accuracy: float = Field(ge=0, allow_inf_nan=False)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None
    # The client can be told with a "locate" event that a question needs the position, and then asks again with it.
    can_locate: bool = False
    position: Position | None = None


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
    # The question in full, as it was understood. The next message may lean on it, such as "and on friday".
    asked: str | None = None
    # The past questions that are listed, in their order, for "answer the second one".
    questions: list[str] = Field(default_factory=list)
    # What the reader can ask Gemini in their own account while our models are at their limit. Only for solving and
    # explaining: facts about the university never come from there.
    for_gemini: str | None = None
    # The past question it is about, so its printed picture can be copied when the text has gaps.
    gemini_question: UUID | None = None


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
