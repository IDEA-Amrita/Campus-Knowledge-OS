import json
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.deps import DB, User
from app.core.exceptions import AppError
from app.models import ChatMessage, Conversation
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationDetail,
    ConversationItem,
    ConversationList,
    MessageItem,
)
from app.services import chat_service

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def chat(request: Request, db: DB, user: User, body: ChatRequest) -> Response | ChatResponse:
    """One JSON answer, or a live stream when the client accepts text/event-stream."""
    message = body.message.strip()
    if not message:
        raise AppError(422, "VALIDATION_ERROR", "Write a question first")
    await chat_service.check_rate(user)
    if body.conversation_id:
        await chat_service.get_conversation(db, user, body.conversation_id)
    streams = "text/event-stream" in request.headers.get("accept", "")
    events = chat_service.reply(
        user,
        message,
        body.conversation_id,
        request,
        position=body.position,
        can_locate=streams and body.can_locate,
    )
    if streams:

        async def stream() -> AsyncIterator[str]:
            async for kind, data in events:
                yield f"event: {kind}\ndata: {json.dumps(data)}\n\n"

        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)
    return await chat_service.whole(events)


@router.get("/conversations")
async def conversations(request: Request, db: DB, user: User) -> ConversationList:
    rows = await db.scalars(
        select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).limit(100)
    )
    items = [ConversationItem(id=row.id, title=row.title, updated_at=row.updated_at) for row in rows]
    return ConversationList(items=items, request_id=request.state.request_id)


@router.get("/conversations/{conversation_id}")
async def conversation(request: Request, db: DB, user: User, conversation_id: UUID) -> ConversationDetail:
    found = await chat_service.get_conversation(db, user, conversation_id)
    rows = await db.scalars(
        select(ChatMessage).where(ChatMessage.conversation_id == found.id).order_by(ChatMessage.created_at)
    )
    messages = [MessageItem.model_validate(row, from_attributes=True) for row in rows]
    return ConversationDetail(id=found.id, title=found.title, messages=messages, request_id=request.state.request_id)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(db: DB, user: User, conversation_id: UUID) -> Response:
    await db.delete(await chat_service.get_conversation(db, user, conversation_id))
    await db.commit()
    return Response(status_code=204)
