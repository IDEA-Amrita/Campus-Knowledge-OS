"""Answers a question: understand it in context, look it up, write from the evidence, check, remember."""

import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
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
from app.processing.campus.calendar import say_date
from app.schemas.auth import CurrentUser
from app.schemas.chat import Answer, ChatResponse, Citation, Lookup, Plan, Position
from app.services import (
    answer_cache,
    audit,
    bus_service,
    calendar_service,
    class_reader,
    class_service,
    course_reader,
    currency,
    day_service,
    event_service,
    follow_up,
    food_service,
    library_service,
    lookup_service,
    notice_facts,
    notice_service,
    people_service,
    place_service,
    plain_words,
    pyq_service,
    quick_plan,
    room_service,
    shuttle_service,
    solution_service,
    teacher_service,
    timetable_service,
    tutor_service,
)
from app.services.calendar_days import group_of
from app.services.lookup_service import Found
from app.services.search_service import Area, Evidence, search

log = structlog.get_logger()
INDIA = timezone(timedelta(hours=5, minutes=30))
HISTORY_MESSAGES = 8
MAX_EVIDENCE = 10
# Measured with the real model: relevant passages score 0.67 and up, unrelated ones 0.62 and down.
CLOSE_SIMILARITY = 0.65
BUSY = "The answer service is busy right now. Try again in a minute."
NOT_WORDED = "I couldn't confirm a summary of this, so here is what the documents say, word for word:"
NO_MODEL = "The AI models are at their limit right now, so I can't write an answer. Try again in a minute."
NOT_RATED = "The campus documents don't say how hard a course is. What it covers may help you judge:"
LIMITED = "The AI models are at their limit right now. These are the closest passages I found, word for word:"
UNVERIFIED = "I found related documents, but couldn't confirm the answer against them, so I'm not showing it."
# Words that many titles share, so they don't point to one document.
_COMMON = set(
    """all and any are but can did for get got has her him his how its may new not off one our out see the too use
    was way who why you about amrita campus class college coimbatore could date dates does form forms from
    have last many much need next please procedure rule rules school should show student students tell that
    there university what when where which will with work would your""".split()
)
Event = tuple[str, dict[str, Any]]
EVERYWHERE: list[Area] = ["campus", "curriculum", "notices"]
OFF_TOPIC = (
    "I can only help with your studies and campus life at Amrita: courses and syllabus, explaining topics, past exam "
    "questions, timetables, exam dates, notices, hostel, food and transport. Ask me about any of those."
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
    if user.section:
        known.append(f"section {user.section}")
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
    db: AsyncSession,
    user: CurrentUser,
    lookup: Lookup,
    question: str,
    today: date,
    message: str,
    only: Area | None = None,
) -> Found:
    if lookup.tool == "timetable":
        named = calendar_service.day_named(message, today)
        if named and not lookup.weekdays:
            lookup = lookup.model_copy(update={"weekdays": [f"{named:%A}".lower()]})
        special = None
        if lookup.about not in ("contact", "faculty"):
            special = await calendar_service.for_class(db, user, message, today, lookup.weekdays)
        if today.weekday() == 6 and timetable_service.asks_now(message):
            special = None  # The next class is on another day.
        if special and (follows := special[1].days[special[0]]["follows"]):
            lookup = lookup.model_copy(update={"weekdays": [follows.lower()]})
        if lookup.teacher and lookup.about != "contact":
            found = await teacher_service.hours(db, user, lookup)
        elif lookup.about == "faculty" and lookup.free:
            found = await teacher_service.free_teachers(db, user, lookup, today)
        else:
            found = await timetable_service.timetable(db, user, lookup, today, message)
        return calendar_service.add_to(found, *special, group=group_of(user.batch_year, today)) if special else found
    if lookup.tool == "exams":
        found = await lookup_service.exams(db, user, lookup, today)
        if lookup.course:
            own = not lookup.programme and not lookup.batch_year
            if not own or not found.missing or not await pyq_service.is_course(db, user, lookup.course):
                return found
            return await calendar_service.not_out_yet(db, user, found, lookup.exam_type, today)
        return await calendar_service.after_exams(db, user, found, lookup.exam_type, message, today)
    if lookup.tool == "courses":
        return await lookup_service.courses(db, user, lookup, today)
    if lookup.tool == "papers":
        return await pyq_service.listing(db, user, lookup)
    if lookup.tool == "notices":
        return await notice_service.listing(db, user)
    # The kind of document is the model's guess: attendance rules are in a regulation, not in a notice.
    areas = [only] if only else EVERYWHERE
    return Found(await _search(db, user, lookup.query or question, areas, lookup.area, message))


async def _search(
    db: AsyncSession,
    user: CurrentUser,
    query: str,
    areas: list[Area],
    prefer: Area | None = None,
    asked: str | None = None,
) -> list[Evidence]:
    settings = get_settings()
    return await search(
        db,
        user,
        query,
        areas,
        limit=settings.top_k_retrieval,
        min_similarity=settings.min_similarity_threshold,
        prefer=prefer,
        asked=asked,
    )


async def _on_campus(
    db: AsyncSession,
    user: CurrentUser,
    message: str,
    previous: dict[str, Any] | None,
    place: dict[str, Any] | None,
    here: place_service.Here | None,
) -> Found | None:
    """The shuttle and the places, from where the reader stands when that is known."""
    now = datetime.now(INDIA)
    if shuttle_service.asked_about(message, previous, now):
        return shuttle_service.asked_about(message, previous, now, here)
    found = place_service.asked_about(message, place, here)
    if found:
        # Without "locate" the reader's position plays no part.
        depends = here if here and (first := place_service.asked_about(message, place)) and first.locate else None
        found.choices = [*found.choices, *shuttle_service.offer(message, depends)]
    return found


@dataclass
class _Reading:
    """One message as the readers of the records get it."""

    said: str  # Without shorthand and slips.
    whole: str  # Completed with what the conversation was about.
    previous: dict[str, Any] | None  # The lookup of the answer before.
    place: dict[str, Any] | None  # The place that was talked about.
    here: place_service.Here | None  # Where the reader stands.
    now: datetime


async def _read_campus(db: AsyncSession, user: CurrentUser, read: _Reading) -> Found | None:
    """Life on the campus, from the records alone. Each reader answers only when it understands every word."""
    today = read.now.date()
    if found := await _on_campus(db, user, read.said, read.previous, read.place, read.here):
        return found
    if found := await class_service.asked_about(db, user, read.said, read.previous, today):
        return found
    if found := await event_service.asked_about(db, read.said, read.previous, today):
        # The calendar prints celebrations and holidays that no mail announces.
        special = await calendar_service.for_class(db, user, read.said, today, []) if found.direct else None
        return calendar_service.add_to(found, *special, classes=False) if special else found
    if found := await food_service.asked_about(db, user, read.whole, read.previous, read.now):
        return found
    if found := await bus_service.asked_about(db, user, read.said):
        return found
    if found := await library_service.asked_about(db, user, read.said, read.previous, read.now):
        return found
    if found := await notice_facts.asked_about(db, user, read.said, today):
        return found
    if found := await calendar_service.asked_about(db, user, read.whole, read.now):
        return await _with_the_classes(db, user, found, read.whole, today)
    if (day := day_service.asks(read.whole, today)) and (found := await _one_day(db, user, day, today)):
        return found
    if found := await room_service.asked_about(db, user, read.whole, read.now):
        return found
    return await people_service.asked_about(db, user, read.said) or await pyq_service.held(db, user, read.said)


async def _with_the_classes(db: AsyncSession, user: CurrentUser, found: Found, asked: str, today: date) -> Found:
    """ "Is there class on friday": the calendar says yes, and then the classes are worth knowing."""
    if not (found.day and found.direct and user.department_code and user.batch_year and user.section):
        return found
    that_day = Lookup(tool="timetable", weekdays=[f"{found.day:%A}".lower()])
    classes = await _look_up(db, user, that_day, asked, today, asked)
    if not classes.direct or classes.missing:
        return found
    if say_date(found.day) not in classes.direct:
        classes.direct = f"{found.direct}\n\n{lookup_service.shifted(classes.direct, len(found.evidence))}"
        classes.evidence = [*found.evidence, *classes.evidence]
    classes.noted = that_day.model_dump(exclude_defaults=True)
    return classes


async def _one_day(db: AsyncSession, user: CurrentUser, day: date, today: date) -> Found | None:
    """ "What is there tomorrow": the classes, with everything else of that day."""
    that_day = Lookup(tool="timetable", weekdays=[f"{day:%A}".lower()])
    # With the date in it, a holiday is said first and not as a note on the regular week.
    dated = f"classes on {day.day} {day:%B %Y}"
    found = await _look_up(db, user, that_day, dated, today, dated)
    if not found.direct:
        return found if found.ask else None
    found = await day_service.with_the_rest(db, user, day, found)
    found.noted = that_day.model_dump(exclude_defaults=True)
    return found


def _finished(found: Found, intent: str) -> tuple[Answer, list[Evidence]] | None:
    """An answer of the records, ready to be shown. None when it does not pass the check."""
    noted = [found.noted] if found.noted else []
    if found.ask or found.missing:
        reason = f"{found.missing}." if found.missing else None
        told = Answer(answer=found.ask, abstained=found.ask is None, abstention_reason=reason, intent=intent)
        return told.model_copy(update={"suggestions": found.choices, "lookups": noted}), []
    if ready := _from_records(found.direct, found.evidence, intent, noted, found.computed):
        return ready.model_copy(update={"suggestions": found.choices, "questions": found.questions}), found.evidence
    return None


async def _second_reading(
    db: AsyncSession, user: CurrentUser, question: str, read: _Reading | None, today: date
) -> tuple[Answer, list[Evidence]] | Lookup | None:
    """The planner wrote an unusual message in plain words, so the records may know the answer after all."""
    again = plain_words.plain(question)
    if read is None or again.lower().strip(" ?.") in (read.said.lower().strip(" ?."), read.whole.lower().strip(" ?.")):
        return None
    off = await _read_campus(db, user, _Reading(again, again, None, None, read.here, read.now))
    if off and not off.locate and (done := _finished(off, "campus")):
        return done
    by_course = await course_reader.read(db, user, again, today, first=True)
    if isinstance(by_course, Found):
        return _finished(by_course, "courses")
    if by_course:
        return by_course
    by_name = await class_reader.read(db, user, calendar_service.with_weekday(again, today), today, None)
    return _finished(by_name, "timetable") if isinstance(by_name, Found) else by_name


async def _answer(
    db: AsyncSession,
    user: CurrentUser,
    message: str,
    history: list[ChatMessage],
    only: Area | None = None,
    position: Position | None = None,
    can_locate: bool = False,
) -> AsyncIterator[tuple[str, Any]]:
    """Yields status and token events, then one ("answer", Answer, evidence) at the end.

    A question that needs the reader's position ends with one "locate" event instead, when the client can give it.
    """
    today = datetime.now(INDIA).date()
    about = _about(user, today)
    read: _Reading | None = None
    previous = ((history[-1].evidence or {}).get("lookups") or [None])[0] if history else None
    if only is None and (solving := await solution_service.wanted(db, user, message, history)):
        yield "status", {"text": "Working out the solution"}
        async for kind, data in solution_service.solve(db, user, *solving):
            yield kind, (data, []) if kind == "answer" else data
        return
    said = plain_words.plain(message) if only is None else message
    whole = follow_up.complete(said, history) if only is None else message
    if only is None:
        here = place_service.stand(position) if position else None
        place = follow_up.place_before(said, history) or previous
        read = _Reading(said, whole, previous, place, None if isinstance(here, str) else here, datetime.now(INDIA))
        off = await _read_campus(db, user, read)
        if off and off.locate and position is None and can_locate:
            yield "locate", {}
            return
        if off and off.locate and isinstance(here, str):
            off.direct = f"{here}\n\n{off.direct}" if off.direct else None
            off.ask = f"{here} {off.ask}" if off.ask else None
        if off and (ready_made := _finished(off, "campus")):
            yield "answer", ready_made
            return
    plain = calendar_service.with_weekday(whole, today)
    if user.batch_year and not (previous and previous.get("semester")):
        plain = quick_plan.with_semester(plain, lookup_service.current_semester(user.batch_year, today))
    quick = await teacher_service.asked_about(db, user, plain, previous, today) if only is None else None
    if quick is None and only is None:
        by_course = await course_reader.read(db, user, whole, today, first=not history)
        if isinstance(by_course, Found):
            if ready_made := _finished(by_course, "courses"):
                yield "answer", ready_made
                return
        else:
            quick = by_course
    if previous and previous.get("tool") in ("canteen", "class_updates", "solution", "place", "shuttle", "event"):
        previous = None
    if previous and previous.get("teacher"):
        previous = {key: value for key, value in previous.items() if key != "teacher"}
    if quick is None and only is None and (quick := quick_plan.read(plain, previous)):
        quick = timetable_service.settle(quick, plain, today, previous)
        if quick_plan.assumes_own_class(quick) and not (user.department_code and user.batch_year and user.section):
            quick = None  # Without a class of one's own, the conversation may still name one.
    if only is None and (quick is None or (quick.tool == "timetable" and quick.course and not quick.teacher)):
        # These rules don't know the names of the courses, so the week of the class has a word in it.
        by_name = await class_reader.read(db, user, plain, today, previous)
        if isinstance(by_name, Found):
            if ready := _from_records(by_name.direct, by_name.evidence, "timetable", [], by_name.computed):
                yield "answer", (ready, by_name.evidence)
                return
        else:
            quick = by_name or quick
    only_search: Plan | None = None
    unknown: str | None = None
    misread = False
    none: Answer | None = None
    if quick:
        yield "status", {"text": _status(quick)}
        found = await _look_up(db, user, quick, whole, today, whole)
        noted = [quick.model_dump(exclude_defaults=True)]
        unknown = found.missing
        # Finding nothing may only mean that these rules misread the sentence, so a model reads it as well.
        misread = quick.tool == "papers" and found.missing is not None and bool(found.choices)
        # "Pyqs of os" names a real course, so there is nothing to misread.
        misread = misread and not await pyq_service.is_course(db, user, quick.course or quick.query or "")
        if misread:
            said = f"{found.missing}."
            none = Answer(answer=None, abstained=True, abstention_reason=said, intent=quick.tool, lookups=noted)
            none = none.model_copy(update={"suggestions": found.choices})
        if found.ask and not found.evidence:
            reply = Answer(answer=found.ask, intent=quick.tool, suggestions=found.choices, lookups=noted)
            yield "answer", (reply, [])
            return
        if found.missing and found.final and not misread:
            reason = f"{found.missing}."
            missing_answer = Answer(
                answer=None, abstained=True, abstention_reason=reason, intent=quick.tool, lookups=noted
            )
            yield "answer", (missing_answer, [])
            return
        if not found.unsure and (
            ready := _from_records(found.direct, found.evidence, quick.tool, noted, found.computed)
        ):
            ready = ready.model_copy(update={"suggestions": found.choices, "questions": found.questions})
            yield "answer", (ready, found.evidence)
            return
    judged = quick_plan.course_judged(message) if only is None and quick is None else None
    cached = None if history or only else await answer_cache.key_for(db, user, message, today)
    if cached and (known := await answer_cache.get(db, user, cached)):
        yield "answer", (known, [])
        return
    try:
        if not history and only is None and quick is None and quick_plan.is_plain_search(message):
            # The words are clear, so the planning model has nothing to add when they match a document well.
            likely = await _search(db, user, message, EVERYWHERE, "campus")
            if _close(likely) or _named(message, likely):
                lookup = Lookup(tool="search", query=message, area="campus")
                only_search = Plan(question=message, lookups=[lookup])
        if only_search:
            plan = only_search
        elif judged:
            asked_course = Lookup(tool="courses", course=judged, about="syllabus")
            plan = Plan(question=message, lookups=[asked_course], needs_reasoning=True)
        elif only:
            plan = Plan(question=message, lookups=[Lookup(tool="search", query=message, area=only)])
        else:
            plan = await _plan(message, history, about)
    except LLMUnavailable:
        # Without a planner the words of the question still find the closest passages.
        plan = Plan(question=message, lookups=[Lookup(tool="search", query=message)])
        likely = await _search(db, user, message, EVERYWHERE, "campus")
        # A passage that sounds alike is no answer to a question about exact records, such as "sem 11 subjects".
        if misread or not _close(likely) or not quick_plan.is_short_and_open(message):
            if unknown:
                known = Answer(answer=None, abstained=True, abstention_reason=f"{unknown}.", intent="courses")
                yield "answer", (known, [])
                return
            pages = _related(message, _named(message, likely), 0)
            if not pages:
                raise
            unwritten = Answer(answer=None, abstained=True, abstention_reason=NO_MODEL, intent="search")
            yield "answer", (unwritten.model_copy(update={"citations": pages}), likely)
            return
    if misread and none and any(lookup.tool == "tutor" for lookup in plan.lookups):
        # Past questions were asked for and there are none. A lesson with made-up ones is offered, not given.
        yield "answer", (none, [])
        return
    question = plan.question or message
    if plan.reply and not plan.lookups:
        # Only small talk is answered in a model's own words. It would answer "capital of Japan" as well.
        chatting = len(message.split()) <= 12 and bool(_SMALL_TALK.search(message.lower()))
        # So is a question back to the reader.
        chatting = chatting or (not plan.off_topic and bool(re.fullmatch(r"[^.!?]+\?", plan.reply.strip())))
        # "Sughalle?" names nothing of the campus, so no document may be shown for it either.
        nothing = plan.off_topic and not quick_plan.names_campus(message)
        # A model may take "how is CGPA calculated" for general knowledge. The documents decide.
        if chatting or nothing or not _close(await _search(db, user, question, EVERYWHERE, None, message)):
            yield "answer", (Answer(answer=plan.reply if chatting else OFF_TOPIC, intent="conversation"), [])
            return
    plan.lookups = [pyq_service.sharpen(lookup, message) for lookup in plan.lookups]
    searches = [lookup.tool for lookup in plan.lookups] in ([], ["search"])
    if searches and only is None and quick_plan.is_general(message):
        if not _close(await _search(db, user, question, EVERYWHERE, None, message)):
            plan.lookups = [Lookup(tool="tutor", topic=question[:200])]
    lesson = next((lookup for lookup in plan.lookups if lookup.tool == "tutor"), None)
    if lesson and only is None:
        async for kind, data in tutor_service.lesson(db, user, lesson, question, message, history, about, today):
            yield kind, data
        return
    if searches and only is None and not judged and not only_search:
        second = await _second_reading(db, user, question, read, today)
        if isinstance(second, Lookup):
            plan.lookups = [second]
        elif second:
            yield "answer", second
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
    settled = computed = False
    questions: list[str] = []
    choices: list[str] = []
    for lookup in lookups:
        yield "status", {"text": _status(lookup)}
        found = await _look_up(db, user, lookup, question, today, message, only)
        if found.ask and not evidence:
            reply = Answer(answer=found.ask, intent=intent, suggestions=found.choices, lookups=remembered)
            yield "answer", (reply, [])
            return
        evidence += found.evidence
        final = final or found.final
        # Its evidence numbers only fit when it is the only lookup.
        direct = found.direct if len(lookups) == 1 else None
        settled, computed = found.settled, found.computed
        questions, choices = found.questions, found.choices
        if found.missing:
            missing.append(found.missing)
    if not evidence and not final and any(lookup.tool != "search" for lookup in lookups):
        yield "status", {"text": "Searching campus documents"}
        evidence = await _search(db, user, question, EVERYWHERE, None, message)

    if only is None and intent == "search":
        # A longer question about a place. The documents seldom say where anything is.
        evidence = [*shuttle_service.mentioned(message), *place_service.mentioned(message), *evidence]
    calendar = await calendar_service.current(db, user) if only is None else None
    named_day = calendar_service.day_named(message, today) if calendar else None
    if calendar and evidence and intent == "search" and named_day in calendar.days:
        evidence = [*calendar.evidence([named_day]), *evidence]  # What the calendar prints for the day in question.

    def abstain(reason: str) -> Answer:
        return Answer(answer=None, abstained=True, abstention_reason=reason, intent=intent, lookups=remembered)

    if not evidence:
        reason = ". ".join(missing) + "." if missing else "I couldn't find this in the campus documents I can read."
        yield "answer", (abstain(reason).model_copy(update={"suggestions": choices}), [])
        return
    from_records = _from_records(direct, evidence, intent, remembered, computed)
    if judged and from_records:
        rated = f"{NOT_RATED}\n\n{from_records.answer}"
        from_records = from_records.model_copy(update={"answer": rated, "partial": True, "confidence": "low"})
    if from_records and not judged and (settled or not plan.needs_reasoning):
        from_records = from_records.model_copy(update={"suggestions": choices, "questions": questions})
        yield "answer", (from_records, evidence)
        return
    unique = {(item.document_id, item.page, item.content): item for item in evidence}
    evidence = list(unique.values())[:MAX_EVIDENCE]

    context = f"{about}\n\nCONVERSATION SO FAR\n{_transcript(history[-4:], 400)}"
    if missing:
        context += f"\n\nNOTE {'. '.join(missing)}."
    yield "status", {"text": "Writing the answer"}
    text, sent = "", 0
    try:
        async for part in grounded.write(get_llm(), question, evidence, context):
            text += part
            if _undecided(text):
                continue
            # A marker can also come later, in pieces, so the last few characters wait for what follows.
            settled_text = _unmarked(text)[: -len(grounded.PARTIAL)]
            if len(settled_text) > sent:
                yield "token", {"text": settled_text[sent:]}
                sent = len(settled_text)
        if sent and (rest := _unmarked(text)[sent:]):
            yield "token", {"text": rest}
    except LLMUnavailable:
        close = _close(evidence) or _named(message, evidence)[:2]
        if from_records is None and not close:
            raise
        yield "answer", (from_records or _passages(LIMITED, question, close, intent, remembered), evidence)
        return
    if grounded.NOT_FOUND in text:
        reason = text.split(grounded.NOT_FOUND, 1)[1].strip()
        reason = grounded.plainly(re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", reason))
        unsure = grounded.unsupported_numbers(reason, evidence, f"{question} {message}")
        if not reason or unsure or calendar_service.contradicted(reason, calendar):
            reason = "The campus documents don't answer this."
        # A page with a like title still helps: how to change the CMS password, when AUMS was asked about.
        titled = {item.document_id for item in _named(message, evidence)}
        close = [item for item in evidence if item.document_id in titled or (item.similarity or 0) >= CLOSE_SIMILARITY]
        close.sort(key=lambda item: item.document_id not in titled)
        refusal = abstain(reason).model_copy(update={"citations": _related(question, close, 0)})
        yield "answer", (refusal, evidence)
        return

    def check(written: str) -> grounded.Checked:
        result = grounded.check(_without_marker(written), f"{question} {message}", evidence)
        wrong_day = calendar_service.contradicted(result.text, calendar)
        return replace(result, problem=result.problem or wrong_day)

    checked = check(text)
    if checked.problem and from_records is None:
        log.warning("answer_rejected", reason=checked.problem)
        yield "status", {"text": "Checking the answer again"}
        text = await _written_again(question, evidence, context, checked.problem)
        checked = check(text)
    if checked.problem or grounded.NOT_FOUND in text:
        close = _close(evidence)
        words = _passages(NOT_WORDED, question, close, intent, remembered) if close else abstain(UNVERIFIED)
        yield "answer", (from_records or words, evidence)
        return
    done = _confirmed(checked, evidence, intent, remembered)
    unpriced = _lacks_the_amount(message, done.answer or "", evidence)
    if unpriced:
        done = done.model_copy(update={"answer": f"{done.answer}\n\n{NO_AMOUNT}"})
    partial = grounded.PARTIAL in text or unpriced
    done = done.model_copy(update={"partial": True, "confidence": "low"}) if partial else done
    if cached:
        await answer_cache.keep(cached, done)
    yield "answer", (done, evidence)


def _lacks_the_amount(message: str, answer: str, evidence: list[Evidence]) -> bool:
    """ "Hostel fees" asks for an amount. When no document gives one, the answer has to say so."""
    asks = _ASKS_AMOUNT.search(message) and not _ASKS_OTHER.search(message)
    if not asks or re.search(r"\bamounts?\b", answer, re.IGNORECASE):
        return False
    return not any(_AMOUNT.search(text) for text in (answer, *(item.content for item in evidence)))


def _undecided(text: str) -> bool:
    """Whether what was written so far can still become one of the markers, which readers never see."""
    start = text.lstrip()
    if start.startswith(grounded.PARTIAL):
        return not start[len(grounded.PARTIAL) :].strip()
    return any(marker.startswith(start[: len(marker)]) for marker in (grounded.NOT_FOUND, grounded.PARTIAL))


def _without_marker(text: str) -> str:
    return grounded.plainly(_unmarked(text))


def _unmarked(text: str) -> str:
    return re.sub(rf"{grounded.PARTIAL}\s*", "", text).lstrip()


NO_AMOUNT = "The documents I have don't state the amount."
_ASKS_AMOUNT = re.compile(r"\b(?:fees?|costs?|prices?|charges?)\b", re.IGNORECASE)
_ASKS_OTHER = re.compile(
    r"\b(?:how (?:do|to|can)|when|where|who|which|deadline|due|last date|pay|paying|refund|receipt|late)\b",
    re.IGNORECASE,
)
_AMOUNT = re.compile(r"(?:₹|\brs\b\.?|\binr\b|\brupees?\b)\s*\d|\d\s*(?:/-|rupees?\b|lakhs?\b)", re.IGNORECASE)


async def _written_again(question: str, evidence: list[Evidence], context: str, problem: str) -> str:
    """One more try for an answer that failed the check. Empty when no model is free."""
    note = (
        f"\n\nNOTE A first draft was refused because {problem}. Copy every code, time and date exactly as printed, "
        "leave out what isn't printed, and put the source number after each fact."
    )
    try:
        return "".join([part async for part in grounded.write(get_llm(), question, evidence, context + note)])
    except LLMUnavailable:
        return ""


def _close(evidence: list[Evidence]) -> list[Evidence]:
    """Passages worth reading without an explanation. Exact lookups have no similarity."""
    return [item for item in evidence if item.similarity is None or item.similarity >= CLOSE_SIMILARITY][:2]


def _named(message: str, evidence: list[Evidence]) -> list[Evidence]:
    """Campus pages and notices whose title holds a telling word of the question, such as "transcript"."""
    words = {word[:7] for word in re.findall(r"[a-z]{3,}", message.lower()) if word not in _COMMON}
    return [
        item
        for item in evidence
        if item.area != "curriculum" and any(re.search(rf"\b{word}", item.document_name.lower()) for word in words)
    ]


def _related(question: str, evidence: list[Evidence], at_least: float | None = None) -> list[Citation]:
    """Pages worth opening although they don't hold the answer. Shown beside a refusal, never as its source."""
    at_least = CLOSE_SIMILARITY if at_least is None else at_least
    pages: dict[UUID, Evidence] = {}
    for item in evidence:
        # A syllabus is seldom of use for a question about campus life.
        if item.area != "curriculum" and (item.similarity or 0) >= at_least:
            pages.setdefault(item.document_id, item)
    return [
        Citation(
            number=number,
            document_id=item.document_id,
            document_name=item.document_name,
            page=item.page,
            section=item.section,
            excerpt=grounded.quotation(item, question),
            source_url=item.source_url,
        )
        for number, item in enumerate(list(pages.values())[:3], 1)
    ]


def _passages(intro: str, question: str, evidence: list[Evidence], intent: str, lookups: list[Any]) -> Answer:
    """The closest passages, word for word, for when no language model can write an answer."""
    parts = [intro]
    for number, item in enumerate(evidence, 1):
        quoted = "\n".join(f"> {line}  " for line in grounded.quotation(item, question).splitlines())
        parts.append(f"**{item.document_name}** [{number}]\n\n{quoted}")
    checked = grounded.check("\n\n".join(parts), question, evidence)
    return _confirmed(checked, evidence, intent, lookups).model_copy(update={"confidence": "low"})


def evidence_year(evidence: list[Evidence], citation: Citation) -> int | None:
    return next((item.year for item in evidence if item.document_id == citation.document_id), None)


def _confirmed(checked: grounded.Checked, evidence: list[Evidence], intent: str, lookups: list[Any]) -> Answer:
    exact = all(item.similarity is None for item in evidence)
    scanned = any("scanned page" in item.content for item in evidence)
    if scanned and "scanned" not in checked.text:
        checked.text += f"\n\n{lookup_service.SCANNED}"
    years = [evidence_year(evidence, citation) for citation in checked.citations]
    if years and all(year and year <= datetime.now(INDIA).year - currency.OLD_AFTER_YEARS for year in years):
        newest = str(max(year for year in years if year))
        if f"from {newest}" not in checked.text and f"{newest} document" not in checked.text:
            checked.text += f"\n\nThis comes from a {newest} document, so check that it still applies."
    confidence: Literal["high", "medium", "low"] = "medium"
    if not checked.exact:
        confidence = "low"
    elif exact and not scanned:
        confidence = "high"
    return Answer(
        answer=checked.text, intent=intent, citations=checked.citations, confidence=confidence, lookups=lookups
    )


def _from_records(
    direct: str | None, evidence: list[Evidence], intent: str, lookups: list[Any], computed: bool = False
) -> Answer | None:
    """The answer made without a language model. It passes the same check as a written one."""
    if direct is None:
        return None
    checked = grounded.check(direct, direct if computed else "", evidence)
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
    position: Position | None = None,
    can_locate: bool = False,
) -> AsyncIterator[Event]:
    """Events for one question: status and token while working, then done or error.

    "locate" ends it early with nothing saved: the client asks again, with the reader's position if it gets one.
    """
    started = time.monotonic()
    async with get_sessionmaker()() as db:
        history = await _history(db, conversation_id) if conversation_id else []
        result: Answer | None = None
        evidence: list[Evidence] = []
        try:
            async for kind, data in _answer(db, user, message, history, only, position, can_locate):
                if kind == "locate":
                    yield kind, data
                    return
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
            document_ids_accessed=sorted(
                {str(item.document_id) for item in evidence} | {str(item.document_id) for item in result.citations}
            ),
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
