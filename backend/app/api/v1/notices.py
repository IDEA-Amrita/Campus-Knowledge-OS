from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from app.api.deps import DB, Admin, User
from app.schemas.chat import ChatResponse
from app.schemas.notice import (
    NoticeDetail,
    NoticeHistory,
    NoticeList,
    NoticeQuery,
    ReminderChange,
    ReminderList,
    ReminderRequest,
)
from app.services import chat_service, notice_service

router = APIRouter(prefix="/notices", tags=["notices"])


@router.get("")
async def feed(
    request: Request,
    db: DB,
    user: User,
    view: Literal["all", "current", "past"] = "all",
    q: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NoticeList:
    items, total = await notice_service.feed(db, user, view=view, search=q, limit=limit, offset=offset)
    return NoticeList(items=items, total=total, request_id=request.state.request_id)


@router.post("/query")
async def query(request: Request, user: User, asked: NoticeQuery) -> ChatResponse:
    """The assistant, limited to notices."""
    await chat_service.check_rate(user)
    return await chat_service.whole(chat_service.reply(user, asked.message.strip(), None, request, only="notices"))


@router.get("/reminders/me")
async def my_reminders(request: Request, db: DB, user: User) -> ReminderList:
    return ReminderList(items=await notice_service.reminders(db, user), request_id=request.state.request_id)


@router.patch("/reminders/{reminder_id}", status_code=204, response_class=Response)
async def change_reminder(db: DB, user: User, reminder_id: UUID, change: ReminderChange) -> None:
    await notice_service.change_reminder(db, user, reminder_id, change.status)


@router.get("/{notice_id}")
async def detail(
    request: Request, db: DB, user: User, notice_id: UUID, lang: Literal["en", "ta"] = "en"
) -> NoticeDetail:
    if lang == "ta":
        await chat_service.check_rate(user)  # The first reader's request uses the language model.
    return await notice_service.detail(db, user, notice_id, lang, request.state.request_id)


@router.get("/{notice_id}/history")
async def history(request: Request, db: DB, user: Admin, notice_id: UUID) -> NoticeHistory:
    return NoticeHistory(items=await notice_service.history(db, user, notice_id), request_id=request.state.request_id)


@router.post("/{notice_id}/reminders", status_code=201)
async def remind(request: Request, db: DB, user: User, notice_id: UUID, asked: ReminderRequest) -> ReminderList:
    await notice_service.remind(db, user, notice_id, asked, request)
    return await my_reminders(request, db, user)
