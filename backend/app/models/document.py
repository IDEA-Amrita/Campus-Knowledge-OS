from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Identified

# "campus" holds timetables, exam schedules, hostel, transport and similar public information.
DOC_TYPES = ("curriculum", "notice", "pyq", "campus")
STATUSES = ("pending", "processing", "indexed", "failed", "discarded")
ORIGINS = ("admin_upload", "watched_folder", "cli_seed", "intranet")


class Document(Identified, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(f"doc_type IN {DOC_TYPES}", name="doc_type"),
        CheckConstraint(f"status IN {STATUSES}", name="status"),
        CheckConstraint(f"source_origin IN {ORIGINS}", name="source_origin"),
        Index("idx_documents_permitted_roles", "permitted_roles", postgresql_using="gin"),
        Index("idx_documents_permitted_depts", "permitted_departments", postgresql_using="gin"),
    )

    filename: Mapped[str] = mapped_column(String(500))
    title: Mapped[str | None] = mapped_column(String(500))
    source_url: Mapped[str | None] = mapped_column(Text)
    storage_path: Mapped[str] = mapped_column(String(1000))
    mime_type: Mapped[str] = mapped_column(String(100), server_default="application/pdf")
    sha256_hash: Mapped[str] = mapped_column(String(64), unique=True)
    doc_type: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(50), server_default="pending", index=True)
    source_origin: Mapped[str] = mapped_column(String(50), server_default="admin_upload")
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    page_count: Mapped[int | None]
    uploaded_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    permitted_roles: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("""'["student","faculty","department_admin","platform_admin"]'::jsonb""")
    )
    # NULL means every department.
    permitted_departments: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    error_message: Mapped[str | None] = mapped_column(Text)
    ingested_at: Mapped[datetime | None]
