from datetime import date, datetime, time
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import Envelope

EventKind = Literal[
    "hackathon", "workshop", "talk", "competition", "placement", "fest", "course", "announcement", "other"
]


class ExtractedEvent(BaseModel):
    """What a language model reads in a mail. Every value is checked against the text before it is kept."""

    title: str
    kind: str = "other"
    starts_on: str | None = Field(default=None, description="YYYY-MM-DD")
    ends_on: str | None = Field(default=None, description="YYYY-MM-DD")
    starts_at: str | None = Field(default=None, description="24-hour HH:MM")
    register_by: str | None = Field(default=None, description="YYYY-MM-DD")
    when_text: str | None = None
    venue: str | None = None
    organiser: str | None = None
    eligibility: str | None = None
    link: int | None = None
    summary: str | None = None


class ExtractedMail(BaseModel):
    personal: bool = False
    events: list[ExtractedEvent] = Field(default_factory=list)

    @field_validator("events", mode="before")
    @classmethod
    def null_is_empty(cls, value: Any) -> Any:
        return value or []


class EventItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: EventKind
    title: str
    summary: str | None
    starts_on: date | None
    ends_on: date | None
    starts_at: time | None
    register_by: date | None
    when_text: str | None
    venue: str | None
    organiser: str | None
    eligibility: str | None
    link: str | None
    received_at: datetime


class EventDetail(EventItem, Envelope):
    subject: str
    # The mail without greetings, signatures and phone numbers.
    original: str


class EventList(Envelope):
    items: list[EventItem]
    total: int
    kinds: list[EventKind]


class HeldMail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sender: str
    subject: str
    received_at: datetime
    reason: str | None


class SenderItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    address: str
    trusted: bool


class MailReport(Envelope):
    """The mailbox, for the administrator."""

    configured: bool
    checked: datetime | None
    problem: str | None
    last_mail: datetime | None
    # Days without any mail, when that is unusual: a forwarding rule may have stopped.
    quiet_days: int | None
    waiting: int
    published: int
    held: list[HeldMail]
    senders: list[SenderItem]


class SenderChoice(BaseModel):
    address: str = Field(min_length=3, max_length=320, pattern=r"^\s*[^@\s,;]*@[\w-]+(?:\.[\w-]+)+\s*$")
    trusted: bool = True
