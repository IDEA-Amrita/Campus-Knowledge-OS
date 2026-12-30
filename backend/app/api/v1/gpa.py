from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import DB, User
from app.schemas.gpa import GpaPlan, GpaRequest, GpaResult
from app.services import class_service, gpa_service

router = APIRouter(prefix="/gpa", tags=["gpa"])


@router.get("")
async def plan(
    request: Request,
    db: DB,
    user: User,
    programme: Annotated[str | None, Query(max_length=40)] = None,
    regulation: Annotated[str | None, Query(max_length=10)] = None,
    semester: Annotated[int | None, Query(ge=1, le=10)] = None,
) -> GpaPlan:
    today = class_service.calendar_today()
    return await gpa_service.plan(db, user, today, programme, regulation, semester, request.state.request_id)


@router.post("")
async def calculate(request: Request, db: DB, user: User, asked: GpaRequest) -> GpaResult:
    """Nothing of it is stored."""
    return await gpa_service.answer(db, user, class_service.calendar_today(), asked, request.state.request_id)
