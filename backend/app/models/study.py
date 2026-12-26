from datetime import date
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Identified


class StudyTopic(Identified, Base):
    """One topic a student was told to study: for which day it was planned, and when they finished it."""

    __tablename__ = "study_topics"
    __table_args__ = (Index("idx_study_topics_once", "user_id", "task", "topic", unique=True),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    task: Mapped[str] = mapped_column(String(300))  # The class update, or the course and day of an official exam.
    topic: Mapped[str] = mapped_column(String(300))
    planned_for: Mapped[date | None]
    done_on: Mapped[date | None]
