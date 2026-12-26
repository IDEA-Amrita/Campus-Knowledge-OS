import re
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Form, Query, Request, Response, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, Admin, PlatformAdmin, Staff
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.models import AuditLog, Document, Notice, User
from app.schemas.admin import (
    AuditItem,
    AuditList,
    DocumentItem,
    DocumentList,
    DocumentStatus,
    SyncReport,
    UploadResponse,
)
from app.schemas.auth import CurrentUser, Role
from app.schemas.notice import NoticeStatus, PendingItem, PendingList, ReviewItem, VerifyRequest
from app.schemas.pyq import ExamKind
from app.services import audit, document_service, notice_service, sync_service
from app.services.rbac import DocType, manager_scope

router = APIRouter(prefix="/admin", tags=["admin"])
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.get("/sync")
async def sync_report(request: Request, _: PlatformAdmin) -> SyncReport:
    """What the last check of the campus intranet changed."""
    last = asdict(await sync_service.report())
    every = get_settings().intranet_sync_hours
    return SyncReport.model_validate({**last, "every_hours": every, "request_id": request.state.request_id})


@router.post("/sync", status_code=202)
async def sync_now(request: Request, db: DB, user: PlatformAdmin) -> SyncReport:
    """Has the intranet checked now instead of at the next regular time."""
    await sync_service.ask()
    audit.record(db, request, "intranet.check_asked", user.id)
    await db.commit()
    return await sync_report(request, user)


@router.get("/documents")
async def documents(
    request: Request,
    db: DB,
    user: Staff,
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
    rows = list(await db.scalars(query.order_by(Document.created_at.desc(), Document.id).limit(limit).offset(offset)))
    found = await db.execute(
        select(Notice.document_id, Notice.id, Notice.status, Notice.title).where(
            Notice.document_id.in_([row.id for row in rows])
        )
    )
    notices = {row.document_id: row for row in found}
    items = []
    for row in rows:
        item = DocumentItem.model_validate(row)
        if notice := notices.get(row.id):
            item.notice_id, item.notice_status = notice.id, notice.status
            item.title = item.title or notice.title
        items.append(item)
    return DocumentList(items=items, total=total, request_id=request.state.request_id)


def _departments(user: CurrentUser, asked: list[str]) -> list[str] | None:
    """Everyone but a platform administrator adds documents for their own department only."""
    if user.role != "platform_admin":
        if not user.department_code:
            raise AppError(403, "FORBIDDEN", "Your account isn't linked to a department")
        return [user.department_code]
    return sorted({code.strip().upper() for code in asked if code.strip()}) or None


@router.post("/documents/upload", status_code=202)
async def upload(
    request: Request,
    response: Response,
    db: DB,
    user: Staff,
    file: UploadFile,
    doc_type: Annotated[Literal["curriculum", "campus", "notice", "pyq"], Form()],
    title: Annotated[str | None, Form(max_length=300)] = None,
    department_code: Annotated[str | None, Form(max_length=20, pattern=r"^[A-Za-z0-9-]+$")] = None,
    regulation_year: Annotated[str | None, Form(pattern=r"^20\d{2}$")] = None,
    subject_code: Annotated[str | None, Form(max_length=30, pattern=r"^[A-Za-z0-9 -]+$")] = None,
    subject_name: Annotated[str | None, Form(max_length=255)] = None,
    branch: Annotated[str | None, Form(max_length=50, pattern=r"^[A-Za-z, ]+$")] = None,
    academic_year: Annotated[int | None, Form(ge=1980, le=2100)] = None,
    exam_type: Annotated[ExamKind | None, Form()] = None,
    semester: Annotated[int | None, Form(ge=1, le=10)] = None,
    permitted_roles: Annotated[list[Role] | None, Form()] = None,
    permitted_departments: Annotated[list[str] | None, Form()] = None,
) -> UploadResponse:
    departments = _departments(user, permitted_departments or [])
    if user.role == "faculty":
        if doc_type not in ("notice", "pyq"):
            raise AppError(403, "FORBIDDEN", "Teachers can add notices and question papers")
        permitted_roles = None
    limit = get_settings().max_upload_mb
    content = await file.read(limit * 1024 * 1024 + 1)
    if len(content) > limit * 1024 * 1024:
        raise AppError(413, "FILE_TOO_LARGE", f"The file is larger than {limit} MB")
    filename = Path((file.filename or "document").replace("\\", "/")).name
    if problem := document_service.problem_with(content, Path(filename).suffix.lower(), doc_type):
        raise AppError(422, "VALIDATION_ERROR", problem)
    if doc_type == "curriculum" and not (department_code and regulation_year):
        raise AppError(422, "VALIDATION_ERROR", "Give the programme code and regulation year of the curriculum")
    details: dict[str, Any] = {
        "department_code": department_code and department_code.upper(),
        "regulation_year": regulation_year,
    }
    if doc_type == "pyq":
        codes = sorted({code for code in re.split(r"[\s,]+", (branch or "").upper()) if code})
        details |= {
            "subject_code": re.sub(r"[\s-]", "", subject_code or "").upper(),
            "subject_name": (subject_name or "").strip(),
            "branch": ",".join(codes),
            "academic_year": academic_year,
            "exam_type": exam_type,
            "semester": semester,
        }
    document_id, created = await document_service.add_document(
        db,
        content=content,
        filename=filename,
        doc_type=doc_type,
        # Notices and question papers name themselves.
        title=(title or "").strip() or (None if doc_type in ("notice", "pyq") else Path(filename).stem),
        metadata={key: value for key, value in details.items() if value},
        # Platform administrators see everything, so their role is always kept.
        permitted_roles=sorted({*permitted_roles, "platform_admin"}) if permitted_roles else None,
        permitted_departments=departments,
        uploaded_by=user.id,
        request=request,
    )
    if created:
        await document_service.enqueue(document_id)
    else:
        response.status_code = 200
    return UploadResponse(
        document_id=document_id,
        duplicate=not created,
        status_url=f"/api/v1/admin/documents/{document_id}",
        request_id=request.state.request_id,
    )


async def _managed(db: AsyncSession, user: CurrentUser, document_id: UUID) -> Document:
    document = await db.scalar(select(Document).where(Document.id == document_id, manager_scope(user)))
    if document is None:
        raise AppError(404, "NOT_FOUND", "That document doesn't exist or isn't yours to manage")
    return document


@router.get("/documents/{document_id}")
async def document_status(request: Request, db: DB, user: Staff, document_id: UUID) -> DocumentStatus:
    document = await _managed(db, user, document_id)
    item = DocumentItem.model_validate(document).model_dump()
    return DocumentStatus(**item, metadata_json=document.metadata_json, request_id=request.state.request_id)


@router.post("/documents/{document_id}/retry", status_code=202)
async def retry(request: Request, db: DB, user: Staff, document_id: UUID) -> DocumentStatus:
    document = await _managed(db, user, document_id)
    if document.status != "failed":
        raise AppError(409, "CONFLICT", "Only a document that failed can be read again")
    await db.execute(update(Document).where(Document.id == document_id).values(status="pending", error_message=None))
    audit.record(db, request, "document.retried", user.id, "document", document_id)
    await db.commit()
    await document_service.enqueue(document_id)
    await db.refresh(document)
    return await document_status(request, db, user, document_id)


@router.get("/notices/pending")
async def pending_notices(
    request: Request,
    db: DB,
    user: Admin,
    status: NoticeStatus = "pending_verification",
    limit: Limit = 50,
    offset: Offset = 0,
) -> PendingList:
    query = select(Notice).join(Document, Document.id == Notice.document_id)
    query = query.where(manager_scope(user), Notice.status == status)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    # The oldest waits longest. Decided notices are listed newest first.
    order = Notice.created_at.asc() if status == "pending_verification" else Notice.updated_at.desc()
    rows = await db.scalars(query.order_by(order, Notice.id).limit(limit).offset(offset))
    items = [
        PendingItem(
            id=row.id,
            document_id=row.document_id,
            title=row.title,
            status=row.status,
            issue_date=row.issue_date,
            created_at=row.created_at,
            issuing_authority=row.issuing_authority,
            has_revision_candidate=row.revision_candidate_id is not None,
        )
        for row in rows
    ]
    return PendingList(items=items, total=total, request_id=request.state.request_id)


@router.get("/notices/{notice_id}")
async def review_notice(request: Request, db: DB, user: Admin, notice_id: UUID) -> ReviewItem:
    return await notice_service.review(db, user, notice_id, request.state.request_id)


@router.post("/notices/{notice_id}/verify")
async def verify_notice(request: Request, db: DB, user: Admin, notice_id: UUID, asked: VerifyRequest) -> ReviewItem:
    await notice_service.decide(db, user, notice_id, asked, request)
    return await notice_service.review(db, user, notice_id, request.state.request_id)


async def _entity_names(db: AsyncSession, rows: list[AuditLog]) -> dict[UUID, str]:
    """What each row is about, for the documents, notices and accounts that still exist."""
    sources = {
        "document": (Document.id, func.coalesce(Document.title, Document.filename)),
        "notice": (Notice.id, Notice.title),
        "user": (User.id, User.email),
    }
    names: dict[UUID, str] = {}
    for kind, (key, name) in sources.items():
        if ids := {row.entity_id for row in rows if row.entity_type == kind and row.entity_id}:
            names |= {found: label for found, label in await db.execute(select(key, name).where(key.in_(ids)))}
    return names


@router.get("/audit-log")
async def audit_log(
    request: Request,
    db: DB,
    user: PlatformAdmin,
    user_id: UUID | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    account: Annotated[str | None, Query(max_length=255, description="Part of the email address")] = None,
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
    if account:
        people = select(User.id).where(User.email.icontains(account.strip(), autoescape=True))
        conditions.append(AuditLog.user_id.in_(people))
    total = await db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0
    found = await db.execute(
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .limit(limit)
        .offset(offset)
    )
    rows = [(row, email) for row, email in found]
    names = await _entity_names(db, [row for row, _ in rows])
    items = [
        AuditItem(
            id=row.id,
            user_email=email,
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            entity_name=names.get(row.entity_id) if row.entity_id else None,
            context=row.context,
            ip_address=str(row.ip_address) if row.ip_address else None,
            request_id=row.request_id,
            created_at=row.created_at,
        )
        for row, email in rows
    ]
    return AuditList(items=items, total=total, request_id=request.state.request_id)
