from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


def record(
    db: AsyncSession,
    request: Request | None,
    action: str,
    user_id: UUID | None = None,
    entity_type: str | None = None,
    entity_id: UUID | None = None,
    **context: Any,
) -> None:
    """Add an audit row to the current transaction. The worker has no
    request. Never pass passwords, tokens or document text."""
    db.add(
        AuditLog(
            action=action,
            user_id=user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            context=context,
            ip_address=request.client.host if request and request.client else None,
            request_id=UUID(request.state.request_id) if request else None,
        )
    )
