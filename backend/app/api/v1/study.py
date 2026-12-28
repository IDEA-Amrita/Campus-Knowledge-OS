from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import DB, User
from app.core.exceptions import AppError
from app.schemas.auth import CurrentUser
from app.schemas.study import PartTick, PracticeList, SolutionText, StudyBoard
from app.services import chat_service, class_service, study_space

router = APIRouter(prefix="/study", tags=["study"])


def _student(user: User) -> CurrentUser:
    if user.role != "student":
        raise AppError(403, "FORBIDDEN", "The study page is for students")
    return user


Student = Annotated[CurrentUser, Depends(_student)]


@router.get("")
async def board(request: Request, db: DB, user: Student) -> StudyBoard:
    """What is ahead and the plan until then. The plan starts from today each time it is opened."""
    return await study_space.board(db, user, class_service.calendar_today(), request.state.request_id)


@router.put("/parts")
async def tick(body: PartTick, request: Request, db: DB, user: Student) -> StudyBoard:
    """Marks one topic as finished or not, and plans the rest again."""
    today = class_service.calendar_today()
    await study_space.tick(db, user, body.task, body.part, body.done, today)
    return await study_space.board(db, user, today, request.state.request_id)


@router.get("/questions")
async def questions(
    request: Request,
    db: DB,
    user: Student,
    task: Annotated[str, Query(min_length=1, max_length=300)],
    part: Annotated[str | None, Query(max_length=300)] = None,
) -> PracticeList:
    today = class_service.calendar_today()
    return await study_space.questions(db, user, task, part, today, request.state.request_id)


@router.post("/solutions/{question_id}")
async def solution(question_id: UUID, request: Request, db: DB, user: User) -> SolutionText:
    """A worked answer to a past question. It counts as a question to the assistant."""
    await chat_service.check_rate(user)
    return await study_space.solution(db, user, question_id, request.state.request_id)
