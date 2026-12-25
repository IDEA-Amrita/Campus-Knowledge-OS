"""Answers a question: understand it in context, look it up, write from the evidence, check, remember."""

import json
import re
import time
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

import structlog
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import grounded_generator as grounded
from app.ai.llm import LLMUnavailable, get_llm
from app.ai.prompts import PLANNER
from app.core.config import get_settings
from app.core.database import get_sessionmaker
from app.core.exceptions import AppError
from app.core.redis import get_redis
from app.models import ChatMessage, Conversation
from app.schemas.auth import CurrentUser
from app.schemas.chat import Answer, ChatResponse, Lookup, Plan
from app.services import (
    audit,
    calendar_service,
    directory_service,
    lookup_service,
    notice_service,
    pyq_service,
    quick_plan,
    teacher_service,
    timetable_service,
)
from app.services.lookup_service import Found
from app.services.search_service import Area, Evidence, search

log = structlog.get_logger()
INDIA = timezone(timedelta(hours=5, minutes=30))
HISTORY_MESSAGES = 8
MAX_EVIDENCE = 10
# Measured with the real model: relevant passages score 0.67 and up, unrelated ones 0.62 and down.
CLOSE_SIMILARITY = 0.65
BUSY = "The answer service is busy right now. Try again in a minute."
UNVERIFIED = "I found related documents, but couldn't confirm the answer against them, so I'm not showing it."
Event = tuple[str, dict[str, Any]]
EVERYWHERE: list[Area] = ["campus", "curriculum", "notices"]
OFF_TOPIC = (
    "I can only answer from Amrita's campus documents: courses and syllabus, timetables, exam dates, notices, "
    "hostel, transport and other campus information. Ask me about any of those."
)
_SMALL_TALK = re.compile(
    r"\b(?:hi+|hello|hey|hai|yo|good (?:morning|afternoon|evening|night)|namaste|vanakkam|thanks?|thank you|thx|ty"
    r"|ok(?:ay)?|bye|cool|great|nice|awesome|sorry|how are you|who are you|what are you|what can you|what do you do"
    r"|help|your name|who (?:made|built|created) you)\b"
)


async def check_rate(user: CurrentUser) -> None:
    redis, window = get_redis(), int(time.time() // 60)
    key = f"chat:{user.id}:{window}"
    count = await redis.incr(key)
    await redis.expire(key, 120)
    if count > get_settings().questions_per_minute:
        headers = {"Retry-After": str(60 - int(time.time()) % 60)}
        raise AppError(429, "RATE_LIMITED", "That's a lot of questions at once. Try again in a minute.", headers)


async def get_conversation(db: AsyncSession, user: CurrentUser, conversation_id: UUID) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise AppError(404, "NOT_FOUND", "That conversation doesn't exist")
    return conversation


async def _history(db: AsyncSession, conversation_id: UUID) -> list[ChatMessage]:
    rows = await db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(HISTORY_MESSAGES)
    )
    return list(rows)[::-1]


def _transcript(history: list[ChatMessage], limit: int = 500) -> str:
    lines = []
    for message in history:
        lines.append(f"{'Student' if message.role == 'user' else 'Assistant'}: {message.content[:limit]}")
        if message.evidence and message.evidence.get("lookups"):
            lines.append(f"(looked up: {json.dumps(message.evidence['lookups'])})")
    return "\n".join(lines) or "(none)"


def _about(user: CurrentUser, today: date) -> str:
    """What the models may know about the reader. No name or email leaves the server."""
    known = [f"role {user.role}"]
    if user.department_code:
        known.append(f"programme {user.department_code}")
    if user.batch_year:
        semester = lookup_service.current_semester(user.batch_year, today)
        known.append(f"batch {user.batch_year}, now in semester {semester}")
    if user.regulation_year:
        known.append(f"regulation {user.regulation_year}")
    return f"TODAY {today:%A} {today.day} {today:%B %Y}\nTHE STUDENT {', '.join(known)}"


async def _plan(message: str, history: list[ChatMessage], about: str) -> Plan:
    prompt = f"{about}\n\nCONVERSATION\n{_transcript(history)}\n\nNEWEST MESSAGE\n{message}"
    return await get_llm(fast=True).generate_json(PLANNER, prompt, Plan)


def _status(lookup: Lookup) -> str:
    if lookup.tool == "timetable":
        named = " ".join(filter(None, [lookup.programme, lookup.section]))
        return f"Reading the {named} timetable" if named else "Reading the timetable"
    if lookup.tool == "exams":
        return "Checking the exam schedules"
    if lookup.tool == "papers":
        return "Looking through question papers"
    if lookup.tool == "notices":
        return "Reading the notices"
    if lookup.tool == "courses":
        return "Looking through the curriculum"
    return "Searching campus documents"


async def _look_up(
    db: AsyncSession, user: CurrentUser, lookup: Lookup, question: str, today: date, message: str
) -> Found:
    if lookup.tool == "timetable":
        named = calendar_service.day_named(message, today)
        if named and not lookup.weekdays:
            lookup = lookup.model_copy(update={"weekdays": [f"{named:%A}".lower()]})
        special = await calendar_service.for_class(db, user, message, today) if lookup.about != "contact" else None
        if special and (follows := special[1].days[special[0]]["follows"]):
            lookup = lookup.model_copy(update={"weekdays": [follows.lower()]})
        if lookup.teacher and lookup.about != "contact":
            found = await teacher_service.hours(db, user, lookup)
        else:
            found = await timetable_service.timetable(db, user, lookup, today, message)
        return calendar_service.add_to(found, *special) if special else found
    if lookup.tool == "exams":
        found = await lookup_service.exams(db, user, lookup, today)
        return found if lookup.course else await calendar_service.after_exams(db, user, found, lookup.exam_type, today)
    if lookup.tool == "courses":
        return await lookup_service.courses(db, user, lookup)
    if lookup.tool == "papers":
        return await pyq_service.listing(db, user, lookup)
    if lookup.tool == "notices":
        return await notice_service.listing(db, user)
    areas = EVERYWHERE
    if lookup.area:
        # A date asked for as campus information is often in a circular.
        areas = ["campus", "notices"] if lookup.area == "campus" else [lookup.area]
    return Found(await _search(db, user, lookup.query or question, areas))


async def _search(db: AsyncSession, user: CurrentUser, query: str, areas: list[Area]) -> list[Evidence]:
    settings = get_settings()
    return await search(
        db, user, query, areas, limit=settings.top_k_retrieval, min_similarity=settings.min_similarity_threshold
    )


async def _answer(
    db: AsyncSession, user: CurrentUser, message: str, history: list[ChatMessage], only: Area | None = None
) -> AsyncIterator[tuple[str, Any]]:
    """Yields status and token events, then one ("answer", Answer, evidence) at the end."""
    today = datetime.now(INDIA).date()
    about = _about(user, today)
    previous = ((history[-1].evidence or {}).get("lookups") or [None])[0] if history else None
    off = await calendar_service.asked_about(db, user, message, today) if only is None else None
    if off is None and only is None:
        off = await directory_service.asked_about(db, user, message)
    if off and (ready := _from_records(off.direct, off.evidence, "campus", [])):
        yield "answer", (ready, off.evidence)
        return
    plain = calendar_service.with_weekday(message, today)
    quick = await teacher_service.asked_about(db, user, plain, previous, today) if only is None else None
    if previous and previous.get("teacher"):
        previous = {key: value for key, value in previous.items() if key != "teacher"}
    if quick is None and only is None and (quick := quick_plan.read(plain, previous)):
        quick = timetable_service.settle(quick, plain, today, previous)
    if quick:
        yield "status", {"text": _status(quick)}
        found = await _look_up(db, user, quick, message, today, message)
        noted = [quick.model_dump(exclude_defaults=True)]
        if found.ask and quick.teacher:
            reply = Answer(answer=found.ask, intent=quick.tool, suggestions=found.choices, lookups=noted)
            yield "answer", (reply, [])
            return
        if found.missing and found.final:
            reason = f"{found.missing}."
            missing_answer = Answer(
                answer=None, abstained=True, abstention_reason=reason, intent=quick.tool, lookups=noted
            )
            yield "answer", (missing_answer, [])
            return
        if not found.unsure and (ready := _from_records(found.direct, found.evidence, quick.tool, noted)):
            yield "answer", (ready, found.evidence)
            return
    try:
        if only:
            plan = Plan(question=message, lookups=[Lookup(tool="search", query=message, area=only)])
        else:
            plan = await _plan(message, history, about)
    except LLMUnavailable:
        # Without a planner the words of the question still find the closest passages.
        plan = Plan(question=message, lookups=[Lookup(tool="search", query=message)])
        if not _close(await _search(db, user, message, EVERYWHERE)):
            raise
    question = plan.question or message
    if plan.reply and not plan.lookups:
        # Only small talk is answered in a model's own words. It would answer "capital of Japan" as well.
        chatting = len(message.split()) <= 12 and _SMALL_TALK.search(message.lower())
        # So is a question back to the reader.
        chatting = chatting or re.fullmatch(r"[^.!?]+\?", plan.reply.strip())
        yield "answer", (Answer(answer=plan.reply if chatting else OFF_TOPIC, intent="conversation"), [])
        return
    lookups = plan.lookups[:3] or [Lookup(tool="search", query=question)]
    if only is None and [lookup.tool for lookup in lookups] == ["search"]:
        # The model often words a question plainly and still sends it to the search instead of the exact records.
        # Only a course code or a list of electives leaves no doubt: "library books" are not textbooks.
        exact = quick_plan.read(question, None)
        if exact and (exact.course_type or re.search(r"\b\d{2}[A-Z]{2,4}\d{3}\b", exact.course or "")):
            lookups = [exact]
    lookups = [timetable_service.settle(lookup, message, today, previous) for lookup in lookups]
    if len(lookups) > 1 and all(item.tool == "courses" and item.course_type and item.topic for item in lookups):
        # Electives of two fields are one list.
        fields = " and ".join(item.topic or "" for item in lookups)
        lookups = [lookups[0].model_copy(update={"topic": fields})]
    remembered = [lookup.model_dump(exclude_defaults=True) for lookup in lookups]
    intent = lookups[0].tool

    evidence: list[Evidence] = []
    missing: list[str] = []
    final = False
    direct: str | None = None
    settled = False
    for lookup in lookups:
        yield "status", {"text": _status(lookup)}
        found = await _look_up(db, user, lookup, question, today, message)
        if found.ask and not evidence:
            reply = Answer(answer=found.ask, intent=intent, suggestions=found.choices, lookups=remembered)
            yield "answer", (reply, [])
            return
        evidence += found.evidence
        final = final or found.final
        # Its evidence numbers only fit when it is the only lookup.
        direct = found.direct if len(lookups) == 1 else None
        settled = found.settled
        if found.missing:
            missing.append(found.missing)
    if not evidence and not final and any(lookup.tool != "search" for lookup in lookups):
        yield "status", {"text": "Searching campus documents"}
        evidence = await _search(db, user, question, EVERYWHERE)

    def abstain(reason: str) -> Answer:
        return Answer(answer=None, abstained=True, abstention_reason=reason, intent=intent, lookups=remembered)

    if not evidence:
        reason = ". ".join(missing) + "." if missing else "I couldn't find this in the campus documents I can read."
        yield "answer", (abstain(reason), [])
        return
    from_records = _from_records(direct, evidence, intent, remembered)
    if from_records and (settled or not plan.needs_reasoning):
        yield "answer", (from_records, evidence)
        return
    unique = {(item.document_id, item.page, item.content): item for item in evidence}
    evidence = list(unique.values())[:MAX_EVIDENCE]

    context = f"{about}\n\nCONVERSATION SO FAR\n{_transcript(history[-4:], 400)}"
    if missing:
        context += f"\n\nNOTE {'. '.join(missing)}."
    yield "status", {"text": "Writing the answer"}
    text, shown = "", False
    try:
        async for part in grounded.write(get_llm(), question, evidence, context):
            text += part
            if shown:
                yield "token", {"text": part}
            elif not grounded.NOT_FOUND.startswith(text.lstrip()[: len(grounded.NOT_FOUND)]):
                shown = True
                yield "token", {"text": text}
    except LLMUnavailable:
        close = _close(evidence)
        if from_records is None and not close:
            raise
        yield "answer", (from_records or _passages(question, close, intent, remembered), evidence)
        return
    if grounded.NOT_FOUND in text:
        reason = text.split(grounded.NOT_FOUND, 1)[1].strip()
        reason = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", reason)
        yield "answer", (abstain(reason or "The campus documents don't answer this."), evidence)
        return
    checked = grounded.check(text, f"{question} {message}", evidence)
    if checked.problem:
        log.warning("answer_rejected", reason=checked.problem)
        yield "answer", (from_records or abstain(UNVERIFIED), evidence)
        return
    yield "answer", (_confirmed(checked, evidence, intent, remembered), evidence)


def _close(evidence: list[Evidence]) -> list[Evidence]:
    """Passages worth reading without an explanation. Exact lookups have no similarity."""
    return [item for item in evidence if item.similarity is None or item.similarity >= CLOSE_SIMILARITY][:2]


def _passages(question: str, evidence: list[Evidence], intent: str, lookups: list[Any]) -> Answer:
    """The closest passages, word for word, for when no language model can write an answer."""
    parts = ["The AI models are at their limit right now. These are the closest passages I found, word for word:"]
    for number, item in enumerate(evidence, 1):
        quoted = "\n".join(f"> {line}  " for line in grounded.excerpt(item, question)[:450].splitlines())
        parts.append(f"**{item.document_name}** [{number}]\n\n{quoted}")
    checked = grounded.check("\n\n".join(parts), question, evidence)
    return _confirmed(checked, evidence, intent, lookups).model_copy(update={"confidence": "low"})


def _confirmed(checked: grounded.Checked, evidence: list[Evidence], intent: str, lookups: list[Any]) -> Answer:
    exact = all(item.similarity is None for item in evidence)
    scanned = any("scanned page" in item.content for item in evidence)
    if scanned and "scanned" not in checked.text:
        checked.text += f"\n\n{lookup_service.SCANNED}"
    confidence: Literal["high", "medium", "low"] = "medium"
    if not checked.exact:
        confidence = "low"
    elif exact and not scanned:
        confidence = "high"
    return Answer(
        answer=checked.text, intent=intent, citations=checked.citations, confidence=confidence, lookups=lookups
    )


def _from_records(direct: str | None, evidence: list[Evidence], intent: str, lookups: list[Any]) -> Answer | None:
    """The answer made without a language model. It passes the same check as a written one."""
    if direct is None:
        return None
    checked = grounded.check(direct, "", evidence)
    return None if checked.problem else _confirmed(checked, evidence, intent, lookups)


async def whole(events: AsyncIterator[Event]) -> ChatResponse:
    """The finished answer, for a client that does not read the stream."""
    async for kind, data in events:
        if kind == "done":
            return ChatResponse.model_validate(data)
        if kind == "error":
            raise AppError(503 if data["code"] == "ANSWERS_BUSY" else 500, data["code"], data["message"])
    raise AppError(500, "INTERNAL_ERROR", "Something went wrong. Try again.")


async def reply(
    user: CurrentUser,
    message: str,
    conversation_id: UUID | None,
    request: Request,
    only: Area | None = None,
) -> AsyncIterator[Event]:
    """Events for one question: status and token while working, then done or error."""
    started = time.monotonic()
    async with get_sessionmaker()() as db:
        history = await _history(db, conversation_id) if conversation_id else []
        result: Answer | None = None
        evidence: list[Evidence] = []
        try:
            async for kind, data in _answer(db, user, message, history, only):
                if kind == "answer":
                    result, evidence = data
                else:
                    yield kind, data
        except LLMUnavailable:
            yield "error", {"code": "ANSWERS_BUSY", "message": BUSY}
            return
        except Exception:
            log.exception("chat_failed")
            yield "error", {"code": "INTERNAL_ERROR", "message": "Something went wrong. Try again."}
            return
        assert result is not None  # noqa: S101 - every path above ends with an answer
        # Both messages are saved together, so a failed question leaves nothing behind.
        now = datetime.now(UTC)
        conversation = await db.get(Conversation, conversation_id) if conversation_id else None
        if conversation is None:
            conversation = Conversation(id=uuid4(), user_id=user.id, title=" ".join(message.split())[:80])
            db.add(conversation)
            await db.flush()
        conversation.updated_at = now
        content = result.answer or result.abstention_reason or ""
        message_id = uuid4()
        shared = {"conversation_id": conversation.id}
        db.add(ChatMessage(**shared, role="user", content=message, created_at=now))
        saved = result.model_dump(mode="json", exclude={"answer"})
        db.add(
            ChatMessage(
                **shared,
                id=message_id,
                role="assistant",
                content=content,
                evidence=saved,
                created_at=datetime.now(UTC),
            )
        )
        audit.record(
            db,
            request,
            "query.executed",
            user.id,
            "conversation",
            conversation.id,
            intent=result.intent,
            abstained=result.abstained,
            document_ids_accessed=sorted({str(item.document_id) for item in evidence}),
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        await db.commit()
        done = ChatResponse(
            **result.model_dump(),
            conversation_id=conversation.id,
            message_id=message_id,
            request_id=request.state.request_id,
        )
        yield "done", done.model_dump(mode="json")
