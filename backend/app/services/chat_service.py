"""Answers a question: understand it in context, look it up, write from the evidence, check, remember."""

import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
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
    calendar_days,
    calendar_service,
    class_reader,
    class_service,
    compare_service,
    course_names,
    course_reader,
    currency,
    day_service,
    degree_facts,
    event_service,
    follow_up,
    food_service,
    gpa_reader,
    guide_service,
    hours_service,
    library_service,
    lookup_service,
    notice_facts,
    notice_service,
    paper_facts,
    people_service,
    place_service,
    plain_words,
    pyq_service,
    question_parts,
    quick_plan,
    room_service,
    rule_facts,
    several,
    shuttle_service,
    small_talk,
    solution_service,
    spelling,
    study_service,
    teacher_service,
    timetable_service,
    topics,
    tutor_service,
    vocabulary,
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
# These words speak of the reader's own class, whatever class the conversation was about.
_OWN_CLASS = re.compile(r"\b(?:we|our|my|us)\b|\b(?:do|am|will|did) i\b|\bi have\b")
_OF_A_CLASS = ("degree", "programme", "section", "semester", "batch_year")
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


async def _plan(message: str, history: list[ChatMessage], about: str, typed: str | None = None) -> Plan:
    prompt = f"{about}\n\nCONVERSATION\n{_transcript(history)}\n\nNEWEST MESSAGE\n{message}"
    prompt += f"\n(typed as: {typed})" if typed else ""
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
            found = await teacher_service.hours(db, user, lookup, message)
        elif lookup.about == "faculty" and lookup.free:
            found = await teacher_service.free_teachers(db, user, lookup, today)
        else:
            found = await timetable_service.timetable(db, user, lookup, today, message)
            if lookup.about == "contact":
                found = await people_service.with_contacts(db, user, found, message)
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
    found = None if food_service.asks_menu(message) else place_service.asked_about(message, place, here)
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
    if found := await guide_service.asked_about(db, user, read.said, read.previous):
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
    if found := await hours_service.asked_about(db, user, read.said):
        return found
    if found := await notice_facts.asked_about(db, user, read.said, today):
        return found
    if found := await rule_facts.asked_about(db, user, read.whole):
        return found
    if found := await calendar_service.asked_about(db, user, read.whole, read.now):
        return await _with_the_classes(db, user, found, read.whole, today)
    if found := event_service.festival(read.said):
        return found
    if (day := day_service.asks(read.whole, today)) and (found := await _one_day(db, user, day, today)):
        return found
    if week := day_service.asks_week(read.said, today):
        return await day_service.week(db, user, week)
    if found := await room_service.asked_about(db, user, read.whole, read.now):
        special = await calendar_service.for_class(db, user, read.whole, today, []) if found.direct else None
        return calendar_service.add_to(found, *special, classes=False) if special else found
    if found := await people_service.asked_about(db, user, read.said):
        return found
    return await pyq_service.held(db, user, read.said) or await paper_facts.how_often(db, user, read.said)


async def _with_the_classes(db: AsyncSession, user: CurrentUser, found: Found, asked: str, today: date) -> Found:
    """ "Is there class on friday": the calendar says yes, and then the classes are worth knowing."""
    if not (found.day and found.direct and user.department_code and user.batch_year and user.section):
        return found
    if say_date(found.day) not in found.direct.split(". ")[0] or calendar_days.NO_CLASSES in found.direct:
        return found  # "This Saturday is a holiday. The next working Saturday is ...".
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
    calendar = await calendar_service.current(db, user)
    if calendar and day in calendar.days and calendar.is_off(day):
        # Nobody needs the regular week of a day without classes.
        off = await calendar_service.asked_about(db, user, f"is {day.day} {day:%B %Y} a holiday", datetime.now(INDIA))
        return await day_service.with_the_rest(db, user, day, off) if off and off.direct else off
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


@dataclass
class _Known:
    """How far the records alone got with a message."""

    whole: str  # The message, completed with what the conversation was about.
    ready: tuple[Answer, list[Evidence]] | None = None  # The finished answer.
    locate: bool = False  # The answer needs the reader's position, which the client can give.
    read: _Reading | None = None
    previous: dict[str, Any] | None = None
    quick: Lookup | None = None  # The records that the message asks for, though they don't settle it.
    unknown: str | None = None  # Why those records have nothing.
    misread: bool = False
    none: Answer | None = None
    compared: bool = False  # The answer is about all the things that the message names.
    typed: str | None = None  # The message before its slips were put right.
    asked: str | None = None  # The question in full, in a model's words.

    @property
    def answered(self) -> bool:
        """The records have what was asked, so it is neither a question back nor a refusal."""
        return self.ready is not None and not self.ready[0].abstained and bool(self.ready[1])


_Ready = tuple[Answer, list[Evidence]]
_Again = Callable[[str], Awaitable[tuple[_Ready | None, _Known]]]


async def _known(
    db: AsyncSession,
    user: CurrentUser,
    message: str,
    history: Sequence[ChatMessage],
    position: Position | None = None,
    can_locate: bool = False,
) -> _Known:
    """What the records alone say, without any language model."""
    today = datetime.now(INDIA).date()
    previous = ((history[-1].evidence or {}).get("lookups") or [None])[0] if history else None
    said = plain_words.from_now(plain_words.plain(message), datetime.now(INDIA))
    if previous and previous.get("section") and _OWN_CLASS.search(said):
        # "What does cse a have now and what do we have": the second half is not about cse a.
        previous = {key: value for key, value in previous.items() if key not in _OF_A_CLASS}
    known = _Known(follow_up.complete(said, history))
    here = place_service.stand(position) if position else None
    place = follow_up.place_before(said, history) or previous
    known.read = _Reading(
        said, known.whole, previous, place, None if isinstance(here, str) else here, datetime.now(INDIA)
    )
    if teaching := await teacher_service.own(db, user, known.whole, today):
        own = teaching if isinstance(teaching, Found) else None
        if isinstance(teaching, Lookup):
            own = await _look_up(db, user, teaching, known.whole, today, known.whole)
            own.noted = teaching.model_dump(exclude_defaults=True)
        if own and (ready_made := _finished(own, "timetable")):
            known.ready = ready_made
            return known
    off = await compare_service.asked_about(db, user, known.whole, previous, known.read.now, known.read.here)
    off = off or await gpa_reader.asked_about(db, user, known.whole, previous, today)
    off = off or await degree_facts.asked_about(db, user, known.whole, today)
    off = off or await _read_campus(db, user, known.read)
    known.compared = off is not None and off.compared
    if off and off.locate and position is None and can_locate:
        known.locate = True
        return known
    if off and off.locate and isinstance(here, str):
        off.direct = f"{here}\n\n{off.direct}" if off.direct else None
        off.ask = f"{here} {off.ask}" if off.ask else None
    if off and (ready_made := _finished(off, "campus")):
        known.ready = ready_made
        return known
    known.compared = False
    plain = calendar_service.with_weekday(known.whole, today)
    if user.batch_year and not (previous and previous.get("semester")):
        plain = quick_plan.with_semester(plain, lookup_service.current_semester(user.batch_year, today))
    quick = await teacher_service.asked_about(db, user, plain, previous, today)
    if quick is None and (by_role := await people_service.role_hours(db, user, plain, today)):
        if ready_made := _finished(by_role, "timetable"):
            known.ready = ready_made
            return known
    if quick is None:
        coded = await lookup_service.with_programme_codes(db, user, known.whole)
        by_course = await course_reader.read(db, user, coded, today, first=not history)
        if isinstance(by_course, Found):
            if ready_made := _finished(by_course, "courses"):
                known.ready, known.compared = ready_made, by_course.compared
                return known
        else:
            quick = by_course
    others = ("canteen", "class_updates", "solution", "place", "shuttle", "event", "comparison", "gpa")
    if previous and previous.get("tool") in others:
        previous = None
    if previous and previous.get("teacher"):
        previous = {key: value for key, value in previous.items() if key != "teacher"}
    known.previous = previous
    named = await lookup_service.with_programme_codes(db, user, plain)
    if quick is None and (quick := quick_plan.read(named, previous)):
        quick = timetable_service.settle(quick, plain, today, previous)
        if quick_plan.assumes_own_class(quick) and not (user.department_code and user.batch_year and user.section):
            quick = None  # Without a class of one's own, the conversation may still name one.
    if quick is None or (quick.tool == "timetable" and quick.course and not quick.teacher):
        # These rules don't know the names of the courses, so the week of the class has a word in it.
        by_name = await class_reader.read(db, user, plain, today, previous)
        if isinstance(by_name, Found):
            if ready := _from_records(by_name.direct, by_name.evidence, "timetable", [], by_name.computed):
                known.ready = ready, by_name.evidence
                return known
        else:
            quick = by_name or quick
    known.quick = quick
    if quick is None:
        return known
    found = await _look_up(db, user, quick, known.whole, today, known.whole)
    if found.unsure and quick.tool == "timetable" and quick.course:
        found = await teacher_service.in_other_classes(db, user, quick, today) or found
    noted = [quick.model_dump(exclude_defaults=True)]
    known.unknown = found.missing
    # Finding nothing may only mean that these rules misread the sentence, so a model reads it as well.
    misread = quick.tool == "papers" and found.missing is not None and bool(found.choices)
    # "Pyqs of os" names a real course, so there is nothing to misread.
    known.misread = misread and not await pyq_service.is_course(db, user, quick.course or quick.query or "")
    if known.misread:
        reason = f"{found.missing}."
        known.none = Answer(answer=None, abstained=True, abstention_reason=reason, intent=quick.tool, lookups=noted)
        known.none = known.none.model_copy(update={"suggestions": found.choices})
    if found.ask and not found.evidence:
        asked = Answer(answer=found.ask, intent=quick.tool, suggestions=found.choices, lookups=noted)
        known.ready = asked, []
    elif found.missing and found.final and not known.misread:
        reason = f"{found.missing}."
        nothing = Answer(answer=None, abstained=True, abstention_reason=reason, intent=quick.tool, lookups=noted)
        known.ready = nothing, []
    elif not found.unsure and (ready := _from_records(found.direct, found.evidence, quick.tool, noted, found.computed)):
        ready = ready.model_copy(update={"suggestions": found.choices, "questions": found.questions})
        known.ready = ready, found.evidence
    return known


def _courses_before(history: Sequence[ChatMessage]) -> list[str]:
    """The courses that the last answers were about, so that "pyqs" goes on with the whole of their names."""
    lookups = [one for item in history[-6:] for one in (item.evidence or {}).get("lookups") or []]
    return [str(one["course"]) for one in lookups if one.get("course")]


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
    care = await guide_service.in_distress(db, user, plain_words.plain(message))
    if care and (help_first := _finished(care, "campus")):
        yield "answer", help_first
        return
    if only:
        async for event in _with_a_model(db, user, message, history, _Known(message), only):
            yield event
        return
    if talk := small_talk.reply(message, history[-1].content if history else ""):
        yield "answer", (Answer(answer=talk[0], intent="conversation", suggestions=talk[1]), [])
        return
    words, short = await vocabulary.current(), await _short_names(db, user)
    typed, read_as, topic = message, None, None
    corrected = spelling.corrected(typed, words, short)
    message = plain_words.opened(corrected)
    history = [_as_meant(history, place, words, short) for place in range(len(history))]
    if more := pyq_service.more_of(plain_words.plain(message), history):
        message, seen = more
        pyq_service.leave_out(db, seen)
    if solving := await solution_service.wanted(db, user, message, history):
        yield "status", {"text": "Working out the solution"}
        async for kind, data in solution_service.solve(db, user, *solving):
            yield kind, (data, []) if kind == "answer" else data
        return
    asked: dict[tuple[str, int, str], _Known] = {}

    async def ask(question: str, before: Sequence[ChatMessage]) -> _Known:
        key = question, len(before), before[-1].content if before else ""
        if key not in asked:
            asked[key] = await _known(db, user, question, before, position, can_locate)
        return asked[key]

    if user.role == "student" and study_service.reports(plain_words.plain(message)):
        # "I finished deadlocks and paging" is written down, so it is read once and as a whole.
        parts = [several.Part(message, message, await ask(message, history), history)]
    else:
        joined = await course_names.joined_words(db, user, " , ".join([message, *_courses_before(history)]))
        plain = plain_words.plain(message)
        if (whole := topics.meant(plain)) and not (history and question_parts.leaning(plain, short)):
            message, topic = whole, plain
        parts = await several.read(ask, message, history, joined, short)
        if not all(part.known.answered or part.known.locate for part in parts):
            # "What tome is it": every word is right, though not in this place.
            for guessed in map(plain_words.opened, spelling.guesses(typed, words, short)):
                others = await several.read(ask, guessed, history, joined, short)
                if all(part.known.answered or part.known.locate for part in others):
                    parts, read_as = others, None if guessed == plain_words.opened(typed) else guessed
                    break
    if any(part.known.locate for part in parts):
        yield "locate", {}
        return
    if len(parts) == 1 and not parts[0].known.ready and _names_nobody(message, history):
        whom = "Whom do you mean? Write the name in the question, and I look it up."
        yield "answer", (Answer(answer=whom, intent="search", asked=message), [])
        return

    async def again(question: str) -> tuple[_Ready | None, _Known]:
        """What the records say to a question that a model wrote in plain words."""
        said = plain_words.opened(question)
        read = await several.read(ask, said, [], await course_names.joined_words(db, user, said), short)
        known: _Known = read[0].known
        if len(read) == 1 or not all(part.known.answered for part in read):
            return known.ready if len(read) == 1 else None, known
        answers = [(part.title, part.known.ready[0], part.known.ready[1]) for part in read if part.known.ready]
        return several.together(answers, short), known

    if corrected != typed:
        for part in parts:
            part.known.typed = typed
    if len(parts) == 1:
        known: _Known = parts[0].known
        if known.ready:
            answer = known.ready[0].model_copy(update={"asked": topic or known.whole})
            yield "answer", (_read_as(answer, read_as), known.ready[1])
            return
        async for kind, data in _with_a_model(db, user, message, history, known, None, again):
            if kind == "answer":
                data = data[0].model_copy(update={"asked": data[0].asked or known.asked or message}), data[1]
            yield kind, data
        return
    done: list[tuple[str, Answer, list[Evidence]]] = []
    for part in parts:
        if part.known.ready:
            answer, sources = part.known.ready
            done.append((part.title, answer, sources))
            continue
        try:
            async for kind, data in _with_a_model(db, user, part.question, part.history, part.known, None, again):
                if kind == "answer":
                    done.append((part.title, data[0], data[1]))
                elif kind == "status":
                    yield kind, data
        except LLMUnavailable:
            done.append((part.title, Answer(answer=None, abstained=True, abstention_reason=BUSY, intent="search"), []))
    answer, sources = several.together(done, short)
    whole = " and ".join(part.known.whole.strip(" ?.!") for part in parts)
    answer = answer.model_copy(update={"asked": topic or whole})
    yield "answer", (_read_as(answer, read_as), sources)


def _names_nobody(message: str, history: Sequence[ChatMessage]) -> bool:
    """ "Is he free at 3" when nobody was spoken of, neither before nor in the message."""
    if not question_parts.of_a_person(message) or len(message.split()) > 9:
        return False
    return not any(question_parts.names_somebody(text) for text in (message, *(one.content for one in history[-6:])))


def _as_meant(
    history: Sequence[ChatMessage], place: int, words: vocabulary.Vocabulary | None, short: set[str]
) -> ChatMessage:
    """A message of the conversation without its slips. It is a copy, so that the stored one stays as it was typed."""
    one = history[place]
    if one.role != "user":
        return one
    said = plain_words.opened(spelling.corrected(one.content, words, short))
    if place + 1 < len(history) and (guessed := _GUESSED.match(history[place + 1].content)):
        said = guessed[1]
    return ChatMessage(role=one.role, content=said, evidence=one.evidence)


_GUESSED = re.compile(r"I read this as \u201c([^\u201d]+)\u201d\.")


def _read_as(answer: Answer, guessed: str | None) -> Answer:
    """An answer to a question that was guessed says which one it is."""
    if not guessed or not answer.answer:
        return answer
    return answer.model_copy(update={"answer": f"I read this as \u201c{guessed}\u201d.\n\n{answer.answer}"})


async def _short_names(db: AsyncSession, user: CurrentUser) -> set[str]:
    """The abbreviations of the reader's own courses, such as "daa"."""
    if not user.department_code:
        return set()
    known = await course_names.courses_of(db, user, user.department_code)
    return {short for course in known for short in course.short if 2 <= len(short) <= 5} - several.NO_LETTERS


async def _with_a_model(
    db: AsyncSession,
    user: CurrentUser,
    message: str,
    history: list[ChatMessage],
    known: _Known,
    only: Area | None = None,
    again: _Again | None = None,
) -> AsyncIterator[tuple[str, Any]]:
    """The answer to what the records alone could not settle."""
    today = datetime.now(INDIA).date()
    about = _about(user, today)
    quick, previous, misread, unknown, none = known.quick, known.previous, known.misread, known.unknown, known.none
    only_search: Plan | None = None
    if quick:
        yield "status", {"text": _status(quick)}
    judged = quick_plan.course_judged(message) if only is None and quick is None else None
    cached = None if history or only else await answer_cache.key_for(db, user, message, today)
    if cached and (kept := await answer_cache.get(db, user, cached)):
        yield "answer", (kept, [])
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
            plan = await _plan(message, history, about, known.typed)
    except LLMUnavailable:
        # Without a planner the words of the question still find the closest passages.
        plan = Plan(question=message, lookups=[Lookup(tool="search", query=message)])
        likely = await _search(db, user, message, EVERYWHERE, "campus")
        near = _close(likely) or (quick_plan.names_campus(message) and _named(message, likely))
        # A passage that sounds alike is no answer to a question about exact records, such as "sem 11 subjects".
        if misread or not near or not quick_plan.is_short_and_open(message):
            if unknown:
                unlisted = Answer(answer=None, abstained=True, abstention_reason=f"{unknown}.", intent="courses")
                yield "answer", (unlisted, [])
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
    known.asked = question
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
    if again and not only_search and not judged and _is_worded_anew(question, known):
        # The planner wrote an unusual message in plain words, so the records may know the answer after all.
        second, read = await again(question)
        if second and (searches or not second[0].abstained):
            yield "answer", (second[0].model_copy(update={"asked": question}), second[1])
            return
        if searches and read.quick and not read.unknown:  # "Library books" are no textbooks of a course.
            plan.lookups = [read.quick]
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


def _is_worded_anew(question: str, known: _Known) -> bool:
    before = {known.whole, known.read.said if known.read else known.whole}
    return plain_words.plain(question).lower().strip(" ?.") not in {one.lower().strip(" ?.") for one in before}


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
