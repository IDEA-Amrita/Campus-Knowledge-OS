from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, String, Text, false, func, text, true
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import EMBEDDING_DIMENSIONS, Base, Identified
from app.models.curriculum import vector_index

NOTICE_STATUSES = ("pending_verification", "active", "superseded", "rejected")


class Notice(Identified, Base):
    __tablename__ = "notices"
    __table_args__ = (
        CheckConstraint(f"status IN {NOTICE_STATUSES}", name="status"),
        Index("idx_notices_effective_date", text("effective_date DESC")),
        Index("idx_notices_title_trgm", "title", postgresql_using="gin", postgresql_ops={"title": "gin_trgm_ops"}),
        Index("idx_notices_audience", "audience_scope", postgresql_using="gin"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    title: Mapped[str] = mapped_column(String(500))
    reference_number: Mapped[str | None] = mapped_column(String(120))
    issuing_authority: Mapped[str | None] = mapped_column(String(255))
    issue_date: Mapped[date | None]
    effective_date: Mapped[date | None]
    expiry_date: Mapped[date | None]
    venue: Mapped[str | None] = mapped_column(String(255))
    audience_scope: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("""'{"roles":["student","faculty"],"departments":[],"batch_years":[]}'::jsonb""")
    )
    plain_summary: Mapped[str | None] = mapped_column(Text)
    tamil_summary: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), server_default="pending_verification", index=True)
    supersedes_id: Mapped[UUID | None] = mapped_column(ForeignKey("notices.id", ondelete="SET NULL"))
    # A likely earlier version found by the system. An administrator confirms it.
    revision_candidate_id: Mapped[UUID | None] = mapped_column(ForeignKey("notices.id", ondelete="SET NULL"))
    diff_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    admin_verified: Mapped[bool] = mapped_column(server_default=false())
    verified_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    verified_at: Mapped[datetime | None]
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class NoticeExtractedAction(Identified, Base):
    __tablename__ = "notice_extracted_actions"

    notice_id: Mapped[UUID] = mapped_column(ForeignKey("notices.id", ondelete="CASCADE"), index=True)
    action_description: Mapped[str] = mapped_column(Text)
    deadline: Mapped[date | None]
    deadline_time: Mapped[time | None]
    deadline_verified: Mapped[bool] = mapped_column(server_default=false())
    verified_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    verified_at: Mapped[datetime | None]
    # Where the notice prints it, so an administrator can compare.
    page_number: Mapped[int | None]
    source_text: Mapped[str | None] = mapped_column(Text)


class NoticeChunk(Identified, Base):
    __tablename__ = "notice_chunks"
    __table_args__ = (
        vector_index("idx_notice_chunks_embedding"),
        Index("idx_notice_chunks_search", "search", postgresql_using="gin"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    notice_id: Mapped[UUID] = mapped_column(ForeignKey("notices.id", ondelete="CASCADE"), index=True)
    content: Mapped[str] = mapped_column(Text)
    section: Mapped[str | None] = mapped_column(String(255))
    page_number: Mapped[int]
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed("to_tsvector('english', content)", persisted=True))


class StudentReminder(Identified, Base):
    """Created only when a user confirms it."""

    __tablename__ = "student_reminders"
    __table_args__ = (
        CheckConstraint("status IN ('scheduled', 'dismissed', 'completed')", name="status"),
        CheckConstraint("confirmed_by_user", name="confirmed"),
        Index("idx_reminders_user_time", "user_id", "remind_at"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    notice_id: Mapped[UUID] = mapped_column(ForeignKey("notices.id", ondelete="CASCADE"))
    action_id: Mapped[UUID | None] = mapped_column(ForeignKey("notice_extracted_actions.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(255))
    remind_at: Mapped[datetime]
    confirmed_by_user: Mapped[bool] = mapped_column(server_default=true())
    status: Mapped[str] = mapped_column(String(20), server_default="scheduled")
