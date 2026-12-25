from datetime import date, time
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, SmallInteger, String, Text, false
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import EMBEDDING_DIMENSIONS, Base, Identified
from app.models.curriculum import vector_index


class CampusChunk(Identified, Base):
    __tablename__ = "campus_chunks"
    __table_args__ = (
        vector_index("idx_campus_chunks_embedding"),
        Index("idx_campus_chunks_search", "search", postgresql_using="gin"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    content: Mapped[str] = mapped_column(Text)
    section: Mapped[str | None] = mapped_column(String(255))
    page_number: Mapped[int]
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed("to_tsvector('english', content)", persisted=True))


class TimetableEntry(Identified, Base):
    """One class in the regular week of one section."""

    __tablename__ = "timetable_entries"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday"),
        Index("idx_timetable_entries_class", "department_code", "semester", "section"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    degree: Mapped[str] = mapped_column(String(20))
    department_code: Mapped[str] = mapped_column(String(20))
    section: Mapped[str] = mapped_column(String(10))
    semester: Mapped[int] = mapped_column(SmallInteger)
    academic_year: Mapped[str | None] = mapped_column(String(10))
    weekday: Mapped[int] = mapped_column(SmallInteger)  # Sunday is 0.
    starts_at: Mapped[time]
    ends_at: Mapped[time]
    title: Mapped[str] = mapped_column(String(255))
    course_code: Mapped[str | None] = mapped_column(String(30))
    room: Mapped[str | None] = mapped_column(String(100))
    is_lab: Mapped[bool] = mapped_column(server_default=false())
    faculty: Mapped[str | None] = mapped_column(String(255))
    helpers: Mapped[str | None] = mapped_column(String(255))  # Co-teaching or assisting staff.
    details_page: Mapped[int] = mapped_column(SmallInteger, server_default="1")  # Where room and staff are printed.


class ExamEntry(Identified, Base):
    __tablename__ = "exam_entries"
    __table_args__ = (
        CheckConstraint("exam_type IN ('midterm', 'end_semester', 'missed_midterm')", name="exam_type"),
        Index("idx_exam_entries_batch", "batch_year", "exam_type", "exam_date"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    degree: Mapped[str] = mapped_column(String(100))
    batch_year: Mapped[int] = mapped_column(SmallInteger)
    exam_type: Mapped[str] = mapped_column(String(20))
    academic_year: Mapped[str] = mapped_column(String(10))
    exam_date: Mapped[date]
    session: Mapped[str] = mapped_column(String(100), server_default="")
    programmes: Mapped[list[str]] = mapped_column(JSONB)
    course: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int]
    from_scan: Mapped[bool] = mapped_column(server_default=false())
