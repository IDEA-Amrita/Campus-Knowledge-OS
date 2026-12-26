from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, SmallInteger, String, Text, false
from sqlalchemy.dialects.postgresql import JSONB, REAL, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import EMBEDDING_DIMENSIONS, Base, Identified
from app.models.curriculum import vector_index

EXAM_TYPES = ("mid_semester", "end_semester", "lab_evaluation", "supplementary", "model", "other")


class PyqPaper(Identified, Base):
    __tablename__ = "pyq_papers"
    __table_args__ = (
        CheckConstraint(f"exam_type IN {EXAM_TYPES}", name="exam_type"),
        Index("idx_pyq_papers_subject", "subject_code", "subject_name"),
        Index("idx_pyq_papers_branch_year", "branch", "academic_year"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    subject_code: Mapped[str | None] = mapped_column(String(30))
    subject_name: Mapped[str] = mapped_column(String(255))
    # Codes joined by commas for a paper several branches wrote. Empty when the paper names none.
    branch: Mapped[str | None] = mapped_column(String(50))
    regulation_year: Mapped[str | None] = mapped_column(String(10))
    academic_year: Mapped[int] = mapped_column(SmallInteger)
    exam_type: Mapped[str] = mapped_column(String(50))
    semester: Mapped[int | None] = mapped_column(SmallInteger)


class PyqQuestion(Identified, Base):
    __tablename__ = "pyq_questions"
    __table_args__ = (
        Index("idx_pyq_questions_unit_marks", "unit_number", "marks"),
        vector_index("idx_pyq_questions_embedding"),
        Index("idx_pyq_questions_search", "search", postgresql_using="gin"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    paper_id: Mapped[UUID] = mapped_column(ForeignKey("pyq_papers.id", ondelete="CASCADE"), index=True)
    question_number: Mapped[str] = mapped_column(String(20))
    sub_question: Mapped[str | None] = mapped_column(String(20))
    question_text: Mapped[str] = mapped_column(Text)
    marks: Mapped[int | None] = mapped_column(SmallInteger)
    is_or_alternative: Mapped[bool] = mapped_column(server_default=false())
    has_diagram: Mapped[bool] = mapped_column(server_default=false())
    page_number: Mapped[int]
    bbox: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    topic_tag: Mapped[str | None] = mapped_column(String(255))
    unit_number: Mapped[int | None] = mapped_column(SmallInteger)
    ocr_confidence: Mapped[float | None] = mapped_column(REAL)
    position: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    search: Mapped[str] = mapped_column(TSVECTOR, Computed("to_tsvector('english', question_text)", persisted=True))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
