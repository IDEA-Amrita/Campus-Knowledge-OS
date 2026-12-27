from datetime import date, datetime, time
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, SmallInteger, String, Text, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Identified

MAIL_STATES = ("held", "new", "read", "skipped")
EVENT_KINDS = (
    "hackathon", "workshop", "talk", "competition", "placement", "fest", "course", "announcement", "other",
)  # fmt: skip


class MailSender(Base):
    """Whose mails are published without a person looking at them, and whose are left out."""

    __tablename__ = "mail_senders"

    address: Mapped[str] = mapped_column(String(320), primary_key=True)
    trusted: Mapped[bool]
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime] = mapped_column(server_default=func.now())


class EventMail(Identified, Base):
    """A mail that reached the mailbox of the app. The text is emptied when it turns out to be nothing for everyone."""

    __tablename__ = "event_mails"
    __table_args__ = (
        CheckConstraint(f"status IN {MAIL_STATES}", name="status"),
        Index("idx_event_mails_status", "status", "received_at"),
    )

    # Of the Message-ID, so a mail that two people pass on is stored once.
    message_key: Mapped[str] = mapped_column(String(64), unique=True)
    sender: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(200))
    tries: Mapped[int] = mapped_column(SmallInteger, server_default="0")


class Event(Identified, Base):
    """Something students can go to, take part in or should know, as a mail told it."""

    __tablename__ = "events"
    __table_args__ = (CheckConstraint(f"kind IN {EVENT_KINDS}", name="kind"),)

    mail_id: Mapped[UUID] = mapped_column(ForeignKey("event_mails.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str | None] = mapped_column(Text)
    starts_on: Mapped[date | None] = mapped_column(index=True)
    ends_on: Mapped[date | None]
    starts_at: Mapped[time | None]
    register_by: Mapped[date | None]
    # The words of the mail, when no exact day could be read.
    when_text: Mapped[str | None] = mapped_column(String(200))
    venue: Mapped[str | None] = mapped_column(String(200))
    organiser: Mapped[str | None] = mapped_column(String(200))
    eligibility: Mapped[str | None] = mapped_column(String(300))
    link: Mapped[str | None] = mapped_column(Text)
    # The last day it matters to anyone.
    current_until: Mapped[date] = mapped_column(index=True)
    hidden: Mapped[bool] = mapped_column(server_default=false())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
