from datetime import date, datetime, time
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import Envelope

Degree = Literal["BTECH", "MTECH", "IMSC", "MSC", "BSC", "BA", "MA", "BSW", "MSW", "PHD", "PGD"]
Reader = Literal["student", "faculty"]
NoticeStatus = Literal["pending_verification", "active", "superseded", "rejected"]


class Audience(BaseModel):
    """Whom a notice is for. An empty list means no limit."""

    roles: list[Reader] = Field(default=["student", "faculty"], min_length=1)
    departments: list[str] = Field(default_factory=list, max_length=80)
    batch_years: list[int] = Field(default_factory=list, max_length=12)
    degrees: list[Degree] = Field(default_factory=list)

    @field_validator("departments")
    @classmethod
    def codes(cls, value: list[str]) -> list[str]:
        return sorted({code.strip().upper()[:20] for code in value if code.strip()})

    @field_validator("batch_years")
    @classmethod
    def years(cls, value: list[int]) -> list[int]:
        if any(not 2010 <= year <= 2100 for year in value):
            raise ValueError("A batch year is the year of admission, such as 2024")
        return sorted(set(value))


class ActionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action_description: str
    deadline: date | None
    deadline_time: time | None
    deadline_verified: bool
    page_number: int | None
    source_text: str | None
    # Whether this line is about the reader's own batch. None when it names no group.
    for_you: bool | None = None


class NoticeItem(BaseModel):
    id: UUID
    document_id: UUID
    title: str
    reference_number: str | None
    issuing_authority: str | None
    issue_date: date | None
    effective_date: date | None
    expiry_date: date | None
    venue: str | None
    plain_summary: str | None
    status: NoticeStatus
    closed: bool
    updates_earlier: bool
    next_action: ActionItem | None


class NoticeList(Envelope):
    items: list[NoticeItem]
    total: int


class NoticeLink(BaseModel):
    id: UUID
    title: str
    issue_date: date | None


class NoticeDetail(NoticeItem, Envelope):
    actions: list[ActionItem]
    tamil_summary: str | None = None
    page_count: int | None
    source_url: str | None
    replaces: NoticeLink | None = None
    replaced_by: NoticeLink | None = None


class HistoryItem(NoticeLink):
    status: NoticeStatus
    verified_at: datetime | None
    # What changed compared with the version before it.
    changes: dict[str, Any] | None


class NoticeHistory(Envelope):
    items: list[HistoryItem]


class NoticeQuery(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class PendingItem(BaseModel):
    id: UUID
    document_id: UUID
    title: str
    status: NoticeStatus
    issue_date: date | None
    created_at: datetime
    issuing_authority: str | None
    has_revision_candidate: bool


class PendingList(Envelope):
    items: list[PendingItem]
    total: int


class ReviewItem(NoticeItem, Envelope):
    """Everything an administrator needs to decide."""

    audience_scope: Audience
    actions: list[ActionItem]
    page_count: int | None
    source_url: str | None
    rejection_reason: str | None
    verified_at: datetime | None
    read_by: Literal["model", "rules", "rules_and_model"]
    scanned: bool
    unreadable_pages: list[int]
    candidate: NoticeLink | None
    diff: dict[str, Any] | None
    supersedes_id: UUID | None
    department_locked: str | None


class ActionCorrection(BaseModel):
    id: UUID | None = None
    action_description: str = Field(min_length=3, max_length=500)
    deadline: date | None = None
    deadline_time: time | None = None


class Corrections(BaseModel):
    """Only the fields that are sent are changed."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=5, max_length=500)
    reference_number: str | None = Field(default=None, max_length=120)
    issuing_authority: str | None = Field(default=None, max_length=255)
    issue_date: date | None = None
    effective_date: date | None = None
    expiry_date: date | None = None
    venue: str | None = Field(default=None, max_length=255)
    plain_summary: str | None = Field(default=None, max_length=3000)
    audience_scope: Audience | None = None
    # The whole list when sent: an action that is missing from it is removed, one without an id is added.
    actions: list[ActionCorrection] | None = Field(default=None, max_length=60)


class VerifyRequest(BaseModel):
    action: Literal["approve", "reject", "reopen"]
    corrections: Corrections = Field(default_factory=Corrections)
    supersedes_id: UUID | None = None
    verified_action_ids: list[UUID] = Field(default_factory=list, max_length=60)
    rejection_reason: str | None = Field(default=None, max_length=1000)


class ReminderRequest(BaseModel):
    action_id: UUID | None = None
    remind_at: datetime
    # A reminder is only ever made by the reader's own click.
    confirmed_by_user: Literal[True]

    @field_validator("remind_at")
    @classmethod
    def has_zone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("Give the time with its time zone")
        return value


class ReminderChange(BaseModel):
    status: Literal["scheduled", "dismissed", "completed"]


class ReminderItem(BaseModel):
    id: UUID
    notice_id: UUID
    title: str
    remind_at: datetime
    status: Literal["scheduled", "dismissed", "completed"]
    due: bool
    deadline: date | None
    # The notice was replaced or withdrawn after the reminder was made.
    notice_changed: bool
    replaced_by: NoticeLink | None


class ReminderList(Envelope):
    items: list[ReminderItem]


class ExtractedAction(BaseModel):
    description: str = Field(
        description="What the reader has to do or know, in a few words, naming the group it is for"
    )
    deadline: str | None = Field(default=None, description="The last date as YYYY-MM-DD, only when printed")
    time: str | None = Field(default=None, description="The time printed with the deadline as 24-hour HH:MM")
    quote: str = Field(default="", description="The words of the notice this comes from, copied exactly")


class ExtractedFacts(BaseModel):
    """What a language model reads in a notice. Every value is checked against the text before it is kept."""

    title: str | None = None
    issuing_authority: str | None = None
    issue_date: str | None = Field(default=None, description="YYYY-MM-DD")
    effective_date: str | None = Field(default=None, description="First day it applies, YYYY-MM-DD")
    expiry_date: str | None = Field(default=None, description="Last day it matters to anyone, YYYY-MM-DD")
    venue: str | None = None
    roles: list[str] = Field(default_factory=list, description="student, faculty or both")
    departments: list[str] = Field(default_factory=list, description="Department codes, only when limited to them")
    plain_summary: str | None = Field(default=None, description="Two to four plain sentences")
    actions: list[ExtractedAction] = Field(default_factory=list)

    @field_validator("roles", "departments", "actions", mode="before")
    @classmethod
    def null_is_empty(cls, value: Any) -> Any:
        return value or []
