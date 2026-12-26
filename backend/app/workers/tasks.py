from typing import Any
from uuid import UUID

from app.services.document_service import ingest


async def ingest_document(ctx: dict[str, Any], document_id: str) -> str:
    return await ingest(UUID(document_id), ctx.get("executor"))
