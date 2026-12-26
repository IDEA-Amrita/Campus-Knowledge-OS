from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import DB, User
from app.schemas.timetable import ClassChoice, TimetableChoices, WeekView
from app.services import week_service

router = APIRouter(prefix="/timetables", tags=["timetables"])


@router.get("/choices")
async def choices(request: Request, db: DB, user: User) -> TimetableChoices:
    return await week_service.choices(db, user, request.state.request_id)


@router.get("/class")
async def of_class(request: Request, db: DB, user: User, wanted: Annotated[ClassChoice, Query()]) -> WeekView:
    return await week_service.of_class(db, user, wanted, request.state.request_id)


@router.get("/teacher")
async def of_teacher(
    request: Request, db: DB, user: User, name: Annotated[str, Query(min_length=2, max_length=255)]
) -> WeekView:
    """Put together from the timetables of the classes they teach."""
    return await week_service.of_teacher(db, user, name, request.state.request_id)
