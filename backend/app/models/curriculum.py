from decimal import Decimal
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, Numeric, SmallInteger, String, Text, false, text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import EMBEDDING_DIMENSIONS, Base, Identified

COURSE_TYPES = ("core", "PE", "NPE", "audit", "mandatory", "project")
CHUNK_TYPES = ("course_summary", "syllabus_unit", "elective_group_summary", "regulation_rule", "general")


def vector_index(name: str) -> Index:
    return Index(
        name,
        "embedding",
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


class CurriculumCourse(Identified, Base):
    __tablename__ = "curriculum_courses"
    __table_args__ = (
        CheckConstraint(f"course_type IN {COURSE_TYPES}", name="course_type"),
        Index("idx_curriculum_course_identity", "course_code", "regulation_year", "department_code", unique=True),
        Index("idx_curriculum_courses_filter", "regulation_year", "department_code", "semester", "course_type"),
        Index(
            "idx_curriculum_courses_name_trgm",
            "course_name",
            postgresql_using="gin",
            postgresql_ops={"course_name": "gin_trgm_ops"},
        ),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    course_code: Mapped[str] = mapped_column(String(30))
    course_name: Mapped[str] = mapped_column(String(255))
    lecture_hours: Mapped[int | None] = mapped_column(SmallInteger)
    tutorial_hours: Mapped[int | None] = mapped_column(SmallInteger)
    practical_hours: Mapped[int | None] = mapped_column(SmallInteger)
    credits: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    course_type: Mapped[str] = mapped_column(String(20), server_default="core")
    semester: Mapped[int | None] = mapped_column(SmallInteger)
    regulation_year: Mapped[str] = mapped_column(String(10))
    department_code: Mapped[str] = mapped_column(String(20))
    elective_group_id: Mapped[str | None] = mapped_column(String(120))
    prerequisites_raw: Mapped[str | None] = mapped_column(Text)
    prerequisites_page: Mapped[int | None]
    ltpc_anomaly: Mapped[bool] = mapped_column(server_default=false())
    source_page: Mapped[int | None]
    # L-T-P-C as printed in a second place, when the document contradicts itself.
    other_load: Mapped[str | None] = mapped_column(String(20))
    other_load_page: Mapped[int | None]


class CurriculumPrerequisite(Identified, Base):
    __tablename__ = "curriculum_prerequisites"
    __table_args__ = (CheckConstraint("relation_type IN ('prerequisite', 'corequisite')", name="relation_type"),)

    course_id: Mapped[UUID] = mapped_column(ForeignKey("curriculum_courses.id", ondelete="CASCADE"), index=True)
    prerequisite_code: Mapped[str] = mapped_column(String(30))
    prerequisite_id: Mapped[UUID | None] = mapped_column(ForeignKey("curriculum_courses.id", ondelete="SET NULL"))
    relation_type: Mapped[str] = mapped_column(String(20), server_default="prerequisite")


class CurriculumChunk(Identified, Base):
    __tablename__ = "curriculum_chunks"
    __table_args__ = (
        CheckConstraint(f"chunk_type IN {CHUNK_TYPES}", name="chunk_type"),
        Index("idx_curriculum_chunks_meta", "metadata", postgresql_using="gin"),
        vector_index("idx_curriculum_chunks_embedding"),
        Index("idx_curriculum_chunks_search", "search", postgresql_using="gin"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[UUID | None] = mapped_column(ForeignKey("curriculum_courses.id", ondelete="SET NULL"), index=True)
    content: Mapped[str] = mapped_column(Text)
    chunk_type: Mapped[str] = mapped_column(String(50))
    section: Mapped[str | None] = mapped_column(String(255))
    page_number: Mapped[int]
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed("to_tsvector('english', content)", persisted=True))
