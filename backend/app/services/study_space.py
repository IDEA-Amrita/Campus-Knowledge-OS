"""The study page: what is ahead, a day-by-day plan, and for each topic the past questions with worked answers.

The dates, topics and questions come from the records. Only the worked answers are written by a model."""

from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMUnavailable
from app.core.exceptions import AppError
from app.models import ClassUpdate
from app.schemas.auth import CurrentUser
from app.schemas.study import PracticeList, SolutionText, StudyBoard, StudyDay, StudyPart, StudyStep, StudyTask
from app.services import class_service, printed_question, pyq_service, solution_service, study_service
from app.services.study_service import Part, Task

QUESTIONS_ON_A_TOPIC = 8
GONE = AppError(404, "NOT_FOUND", "This isn't part of your plan any more. Load the page again")


async def board(db: AsyncSession, user: CurrentUser, today: date, request_id: str) -> StudyBoard:
    ahead = await class_service.ahead(db, user, today)
    tasks = [task for task, _ in ahead]
    await study_service.remember(db, user, tasks)
    days, late = study_service.arrange(tasks, today)
    await study_service.save_plan(db, user, days)
    await db.commit()
    return StudyBoard(
        today=today,
        tasks=[_task(task, update) for task, update in ahead],
        days=[
            StudyDay(day=day, steps=[StudyStep(task=task.key, part=part.key if part else None) for task, part in doing])
            for day, doing in days.items()
        ],
        moved=[part.name for _, part in late],
        needs_section=not user.section,
        request_id=request_id,
    )


def _task(task: Task, update: ClassUpdate | None) -> StudyTask:
    private = update is not None and update.only_for is not None
    by = "you" if private else update.posted_name if update else task.source.document_name
    return StudyTask(
        key=task.key,
        update_id=update.id if update else None,
        kind=task.kind,
        subject=task.subject,
        title=task.title,
        course=task.course,
        due=task.due,
        at=f"{update.due_time:%H:%M}" if update and update.due_time else None,
        venue=update.venue if update else None,
        details=update.details if update else None,
        posted_by=by,
        private=private,
        unsaid=task.unsaid,
        parts=[
            StudyPart(
                key=part.key,
                name=part.name,
                covers=part.covers,
                unit=part.unit,
                done=part.done_on is not None,
                planned_for=part.planned_for,
            )
            for part in task.parts
        ],
    )


async def _wanted(db: AsyncSession, user: CurrentUser, key: str, today: date) -> Task:
    found = next((task for task, _ in await class_service.ahead(db, user, today) if task.key == key), None)
    if found is None:
        raise GONE
    return found


def _part(task: Task, key: str) -> Part:
    found = next((part for part in task.parts if part.key == key), None)
    if found is None:
        raise GONE
    return found


async def tick(db: AsyncSession, user: CurrentUser, task: str, part: str, done: bool, today: date) -> None:
    wanted = await _wanted(db, user, task, today)
    if not await study_service.mark(db, user, wanted, part, done, today):
        raise GONE
    await db.commit()


async def questions(
    db: AsyncSession, user: CurrentUser, task: str, part: str | None, today: date, request_id: str
) -> PracticeList:
    """Past questions on one topic, or the newest whole paper for the last day."""
    wanted = await _wanted(db, user, task, today)
    if part is not None:
        rows = await study_service.practice(db, user, wanted, _part(wanted, part), QUESTIONS_ON_A_TOPIC)
        return PracticeList(paper=None, items=[pyq_service.item(row) for row in rows], request_id=request_id)
    if not wanted.course or wanted.kind == "assignment":
        return PracticeList(paper=None, items=[], request_id=request_id)
    newest = None
    if "lab" in wanted.title.lower():
        newest = await pyq_service.newest(db, user, wanted.course, lab=True)
    # Without a paper of a lab evaluation, the last written exam is better than nothing. Its name is shown.
    newest = newest or await pyq_service.newest(db, user, wanted.course, lab=False)
    if newest is None:
        return PracticeList(paper=None, items=[], request_id=request_id)
    rows = await pyq_service.of_paper(db, user, newest[0].id)
    return PracticeList(
        paper=pyq_service.name_of(newest[0]), items=[pyq_service.item(row) for row in rows], request_id=request_id
    )


async def solution(db: AsyncSession, user: CurrentUser, question_id: UUID, request_id: str) -> SolutionText:
    found = await pyq_service.question(db, user, question_id, request_id)  # Checks that the reader may see it.
    seen = await printed_question.read(db, found)
    await db.commit()  # A model can take a minute, and the connection isn't needed for that.
    try:
        text = await solution_service.written(found, seen)
    except LLMUnavailable:
        raise AppError(503, "AI_BUSY", solution_service.BUSY) from None
    return SolutionText(
        question_id=question_id,
        text=text,
        notes=[solution_service.LABEL, *solution_service.cautions(found, seen)],
        request_id=request_id,
    )
