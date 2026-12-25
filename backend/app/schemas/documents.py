from datetime import datetime
from typing import Any
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


DocumentType = Literal["curriculum", "notice", "pyq", "campus", "other"]


class DocumentAccepted(BaseModel):
    document_id: UUID
    version_id: UUID
    status: str
    status_url: str
    request_id: UUID


class DocumentStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    filename: str
    doc_type: str
    status: str
    sha256_hash: str
    file_size_bytes: int
    error_code: str | None
    error_message: str | None
    unverified_extractions: dict[str, Any] | None = None
    extraction: dict[str, Any] | None = None
    created_at: datetime
    processing_stage: str | None = None
    attempts: int = 0
