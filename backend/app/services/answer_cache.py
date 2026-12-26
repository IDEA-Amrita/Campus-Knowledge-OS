"""Remembers written answers for a few hours, because students ask the same things and free models are limited.

An answer is only shared between readers with the same role, department, batch and regulation, on the same day, and
only while the documents have not changed. Every document it cites is checked again for the reader who gets it.
"""

import hashlib
import json
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import prompts
from app.core.redis import get_redis
from app.models import Document, Notice
from app.schemas.auth import CurrentUser
from app.schemas.chat import Answer
from app.services.rbac import reader_scope

KEEP_SECONDS = 8 * 3600
VERSION = 3  # Raise it when answers are made differently, so older ones are not shown again.


async def key_for(db: AsyncSession, user: CurrentUser, message: str, today: date) -> str:
    documents = (await db.execute(select(func.count(), func.max(Document.ingested_at)).select_from(Document))).one()
    notices = await db.execute(
        select(Notice.status, func.count(), func.max(Notice.verified_at)).group_by(Notice.status)
    )
    parts = [
        VERSION,
        " ".join(message.lower().split()).strip(" ?.!"),
        user.role,
        user.department_code,
        user.batch_year,
        user.regulation_year,
        user.section,
        today,
        *documents,
        *sorted(map(str, notices)),
        prompts.PLANNER,
        prompts.ANSWER,
    ]
    return f"answer:{hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()}"


async def get(db: AsyncSession, user: CurrentUser, key: str) -> Answer | None:
    saved = await get_redis().get(key)
    if saved is None:
        return None
    answer = Answer.model_validate_json(saved)
    cited: set[UUID] = {citation.document_id for citation in answer.citations}
    allowed = await db.scalar(
        select(func.count()).select_from(Document).where(reader_scope(user), Document.id.in_(cited))
    )
    return answer if allowed == len(cited) else None


async def keep(key: str, answer: Answer) -> None:
    await get_redis().set(key, answer.model_dump_json(), ex=KEEP_SECONDS)
