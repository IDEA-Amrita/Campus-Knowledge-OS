from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.api.deps import DB, User
from app.schemas.pyq import ExamKind, PaperChoices, PaperList, PaperSearch, QuestionDetail, QuestionList
from app.services import pyq_service

router = APIRouter(prefix="/pyq", tags=["question papers"])


@router.post("/search")
async def search(request: Request, db: DB, user: User, asked: PaperSearch) -> QuestionList:
    items, total, subject, topics = await pyq_service.search(db, user, asked)
    return QuestionList(items=items, total=total, subject=subject, topics=topics, request_id=request.state.request_id)


@router.get("/choices")
async def choices(request: Request, db: DB, user: User) -> PaperChoices:
    return await pyq_service.choices(db, user, request.state.request_id)


@router.get("/papers")
async def papers(
    request: Request,
    db: DB,
    user: User,
    subject: Annotated[str | None, Query(max_length=255)] = None,
    branches: Annotated[list[str] | None, Query(max_length=20)] = None,
    year_from: Annotated[int | None, Query(ge=1980, le=2100)] = None,
    year_to: Annotated[int | None, Query(ge=1980, le=2100)] = None,
    exam_type: ExamKind | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaperList:
    asked = PaperSearch(
        subject=subject, branches=branches or [], year_from=year_from, year_to=year_to, exam_type=exam_type, limit=limit
    )
    items, total = await pyq_service.papers(db, user, asked.model_copy(update={"offset": offset}))
    return PaperList(items=items, total=total, request_id=request.state.request_id)


@router.get("/questions/{question_id}")
async def question(request: Request, db: DB, user: User, question_id: UUID) -> QuestionDetail:
    return await pyq_service.question(db, user, question_id, request.state.request_id)
