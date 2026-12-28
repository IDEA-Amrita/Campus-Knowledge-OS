from datetime import date, datetime, time
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, SmallInteger, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Identified

KINDS = ("evaluation", "assignment", "class_change", "other")


class ClassUpdate(Identified, Base):
    """What a teacher or class representative told one class, such as the date of a lab evaluation."""

    __tablename__ = "class_updates"
    __table_args__ = (
        CheckConstraint(f"kind IN {KINDS}", name="kind"),
        CheckConstraint("status IN ('active', 'withdrawn')", name="status"),
        Index("idx_class_updates_class", "department_code", "batch_year", "due_date"),
    )

    department_code: Mapped[str] = mapped_column(String(20))
    batch_year: Mapped[int] = mapped_column(SmallInteger)
    section: Mapped[str | None] = mapped_column(String(10))  # Empty for every section of the batch.
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    course_code: Mapped[str | None] = mapped_column(String(30))
    course_name: Mapped[str | None] = mapped_column(String(255))
    topics: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date]
    due_time: Mapped[time | None]
    venue: Mapped[str | None] = mapped_column(String(100))
    details: Mapped[str | None] = mapped_column(Text)
    # A student's own entry. Empty when the class sees it.
    only_for: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), server_default="active")
    posted_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    posted_name: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
