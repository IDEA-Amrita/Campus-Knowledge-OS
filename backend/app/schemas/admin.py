from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.common import Envelope


class DocumentItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    title: str | None
    doc_type: str
    status: str
    page_count: int | None
    permitted_roles: list[str]
    permitted_departments: list[str] | None
    error_message: str | None
    created_at: datetime
    notice_id: UUID | None = None
    notice_status: str | None = None


class DocumentStatus(DocumentItem, Envelope):
    metadata_json: dict[str, Any]


class SyncReport(Envelope):
    """The last check of the campus intranet."""

    every_hours: int  # 0 means that it only runs when somebody asks.
    state: str
    started: datetime | None
    finished: datetime | None
    problem: str | None
    checked: int
    added: int
    changed: int
    removed: int
    papers: int
    failed: list[str]
    waiting: list[str]


class UploadResponse(Envelope):
    document_id: UUID
    duplicate: bool
    status_url: str


class DocumentList(Envelope):
    items: list[DocumentItem]
    total: int


class AuditItem(BaseModel):
    id: UUID
    user_email: str | None
    action: str
    entity_type: str | None
    entity_id: UUID | None
    entity_name: str | None
    context: dict[str, Any]
    ip_address: str | None
    request_id: UUID | None
    created_at: datetime


class AuditList(Envelope):
    items: list[AuditItem]
    total: int
