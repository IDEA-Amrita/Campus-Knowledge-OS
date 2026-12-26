"""Updates for one class: a teacher or class representative writes, and the students of the class read."""

from uuid import UUID

from fastapi import APIRouter, Request, Response

from app.api.deps import DB, Staff, User
from app.core.exceptions import AppError
from app.schemas.class_update import (
    Draft,
    LineRequest,
    PostingChoices,
    PostRequest,
    RepItem,
    RepList,
    RepRequest,
    TopicTick,
    UpdateItem,
    UpdateList,
)
from app.services import class_service

router = APIRouter(prefix="/classes", tags=["classes"])


@router.get("/updates")
async def updates(request: Request, db: DB, user: User, past: bool = False) -> UpdateList:
    return await class_service.updates(db, user, class_service.calendar_today(), past, request.state.request_id)


@router.get("/choices")
async def choices(request: Request, db: DB, user: User) -> PostingChoices:
    return await class_service.choices(db, user, class_service.calendar_today(), request.state.request_id)


@router.post("/updates/read")
async def read(body: LineRequest, request: Request, db: DB, user: User) -> Draft:
    """Splits one typed line into fields. Nothing is stored until it is posted."""
    if user.role == "student" and not user.is_class_rep:
        raise AppError(403, "FORBIDDEN", "Only teachers and class representatives can post updates")
    today = class_service.calendar_today()
    return await class_service.read_line(db, user, body.text, today, request.state.request_id)


@router.post("/updates", status_code=201)
async def post(body: PostRequest, request: Request, db: DB, user: User) -> UpdateItem:
    return await class_service.post(db, request, user, body, class_service.calendar_today())


@router.put("/updates/{update_id}")
async def change(update_id: UUID, body: PostRequest, request: Request, db: DB, user: User) -> UpdateItem:
    return await class_service.change(db, request, user, update_id, body, class_service.calendar_today())


@router.put("/updates/{update_id}/topics")
async def tick(update_id: UUID, body: TopicTick, db: DB, user: User) -> UpdateItem:
    """Marks a topic as finished, for this student only. The next study plan leaves it out."""
    return await class_service.tick(db, user, update_id, body, class_service.calendar_today())


@router.delete("/updates/{update_id}", status_code=204)
async def withdraw(update_id: UUID, request: Request, db: DB, user: User) -> Response:
    """Takes it back. The row stays, so the audit log can still name it."""
    await class_service.withdraw(db, request, user, update_id)
    return Response(status_code=204)


@router.get("/representatives")
async def representatives(request: Request, db: DB, user: Staff) -> RepList:
    rows = await class_service.representatives(db, user)
    return RepList(items=[RepItem.model_validate(row) for row in rows], request_id=request.state.request_id)


@router.post("/representatives", status_code=201)
async def appoint(body: RepRequest, request: Request, db: DB, user: Staff) -> RepList:
    await class_service.appoint(db, request, user, body)
    return await representatives(request, db, user)


@router.delete("/representatives/{student_id}", status_code=204)
async def dismiss(student_id: UUID, request: Request, db: DB, user: Staff) -> Response:
    await class_service.dismiss(db, request, user, student_id)
    return Response(status_code=204)
