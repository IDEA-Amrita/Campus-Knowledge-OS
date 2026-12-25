from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from app.api.deps import DB, Admin, PlatformAdmin
from app.models import AuditLog, Document, User
from app.schemas.admin import AuditItem, AuditList, DocumentItem, DocumentList
from app.services.rbac import DocType, manager_scope

router = APIRouter(prefix="/admin", tags=["admin"])
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.get("/documents")
async def documents(
    request: Request,
    db: DB,
    user: Admin,
    doc_type: DocType | None = None,
    status: str | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> DocumentList:
    query = select(Document).where(manager_scope(user))
    if doc_type:
        query = query.where(Document.doc_type == doc_type)
    if status:
        query = query.where(Document.status == status)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = await db.scalars(query.order_by(Document.created_at.desc(), Document.id).limit(limit).offset(offset))
    return DocumentList(
        items=[DocumentItem.model_validate(row) for row in rows], total=total, request_id=request.state.request_id
    )


@router.get("/audit-log")
async def audit_log(
    request: Request,
    db: DB,
    user: PlatformAdmin,
    user_id: UUID | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    since: Annotated[datetime | None, Query(alias="from")] = None,
    until: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> AuditList:
    wanted = {"user_id": user_id, "action": action, "entity_type": entity_type}
    conditions = [getattr(AuditLog, name) == value for name, value in wanted.items() if value is not None]
    if since:
        conditions.append(AuditLog.created_at >= since)
    if until:
        conditions.append(AuditLog.created_at <= until)
    total = await db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0
    rows = await db.execute(
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .limit(limit)
        .offset(offset)
    )
    items = [
        AuditItem(
            id=row.id,
            user_email=email,
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            context=row.context,
            ip_address=str(row.ip_address) if row.ip_address else None,
            request_id=row.request_id,
            created_at=row.created_at,
        )
        for row, email in rows
    ]
    return AuditList(items=items, total=total, request_id=request.state.request_id)
