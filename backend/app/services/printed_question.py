"""Reads a printed question again from its picture, when the text has lost its formulas or it has a figure.

The reading comes from a model, so it is shown to the reader next to the original."""

import asyncio
import hashlib
import re
from typing import ClassVar

import structlog
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMUnavailable, get_llm
from app.ai.plain_math import readable
from app.ai.prompts import PICTURE_READER
from app.core.exceptions import AppError
from app.core.redis import get_redis
from app.models import Document
from app.schemas.pyq import QuestionDetail
from app.services.pictures import picture

log = structlog.get_logger()
KEEP_SECONDS = 180 * 24 * 3600
SCALE, PAGE_SCALE = 2.0, 1.3  # Small letters stay clear, and the free models count every pixel.
MOST_PAGES = 3
PATIENCE_SECONDS = 15
LONGEST_SECONDS = 30  # The answer still has to be written, and it can do without the reading.
SAME_WORDS = 0.6


class PrintedQuestion(BaseModel):
    LONGEST_REPLY: ClassVar[int] = 2500

    question: str
    figure: str = ""
    unsure: list[str] = Field(default_factory=list)


def is_needed(found: QuestionDetail) -> bool:
    return found.bbox is not None and (found.check_original or found.has_diagram or found.scanned)


_NUMBERED = re.compile(r"^\s*(?:Q\s*\.?\s*)?\d{1,2}\s*[.)]\s+")


def _clean(text: str) -> str:
    return readable(re.sub(r"\\n(?![a-z])", "\n", text)).strip()  # Some models write a line break as two signs.


def _is_the_same(read: str, text: str) -> bool:
    """Whether the reading is of this question and not of its neighbour. The plain words of the text can be trusted."""
    words = set(re.findall(r"[a-z]{4,}", text.lower()))
    return not words or len(words & set(re.findall(r"[a-z]{4,}", read.lower()))) >= SAME_WORDS * len(words)


async def _pictures(document: Document, found: QuestionDetail) -> list[bytes]:
    box = found.bbox
    if box is None:
        return []
    shown = [await picture(document, found.page_number, SCALE, (box.x0, box.y0, box.x1, box.y1))]
    for more in box.rest[: MOST_PAGES - 1]:
        shown.append(await picture(document, more.page, SCALE, (more.x0, more.y0, more.x1, more.y1)))
    if found.has_diagram:
        shown.append(await picture(document, found.page_number, PAGE_SCALE))
    return shown


async def read(db: AsyncSession, found: QuestionDetail) -> PrintedQuestion | None:
    """None when the text is good enough, or when no model could read the picture. The caller has checked the access."""
    document = await db.get(Document, found.document_id) if is_needed(found) else None
    if document is None:
        return None
    try:
        pictures = await _pictures(document, found)
    except AppError:
        return None
    request = f"QUESTION {found.number}\nTEXT\n<<<\n{found.text}\n>>>"
    digest = hashlib.sha256(b"\0".join([PICTURE_READER.encode(), request.encode(), *pictures])).hexdigest()
    redis, key = get_redis(), f"printed:{digest}"
    if kept := await redis.get(key):
        return PrintedQuestion.model_validate_json(kept)
    try:
        llm = get_llm(pictures=True, patience=PATIENCE_SECONDS)
        async with asyncio.timeout(LONGEST_SECONDS):
            seen = await llm.read_pictures(PICTURE_READER, request, pictures, PrintedQuestion)
    except (LLMUnavailable, TimeoutError):
        return None
    seen = PrintedQuestion(
        question=_NUMBERED.sub("", _clean(seen.question), count=1),
        figure=_clean(seen.figure),
        unsure=[" ".join(readable(line).split())[:200] for line in seen.unsure[:5] if line.strip()],
    )
    if not seen.question or not (found.scanned or _is_the_same(seen.question, found.text)):
        log.warning("printed_question_refused", question=str(found.id))
        return None
    await redis.set(key, seen.model_dump_json(), ex=KEEP_SECONDS)
    return seen
