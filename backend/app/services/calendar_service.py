"""Holidays, working days and semester dates from the academic calendar."""

import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.processing.campus.calendar import say_date
from app.processing.common.text_dates import MONTH, find_dates
from app.schemas.auth import CurrentUser
from app.services import calendar_days, calendar_reader
from app.services.calendar_days import Calendar, group_of
from app.services.calendar_reader import NUMBER, WHOLE_DATE, day_named
from app.services.lookup_service import DAYS, Found, shifted
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

__all__ = ["WHOLE_DATE", "Calendar", "day_named"]
CATEGORY = "academic_calendar"
_NAMES_A_CLASS = re.compile(
    r"\b(?:last|previous|past|over)\b|\b20\d\d\b|\bbatch\b|\byears?\b|\bsem(?:ester)? ?\d"
    r"|\b(?:cse|ece|eee|mech|mee|cce|aie|cys|rai|elc|civil|cie|che|aee)\b"
)
_LESSONS = re.compile(r"\b(?:class(?:es)?|free|time\s?table|slots?|periods?|hours?|labs?)\b")
# "Is there college tomorrow" asks about the day first and about the classes second.
_IS_IT_OPEN = re.compile(
    r"\b(?:is|are|do|does|will|did|have|has)\b.*\b(?:college|class(?:es)?|working|holiday|leave|off)\b"
    r"|\b(?:college|class(?:es)?) (?:there|undo|irukka|or not)\b"
)
_WEEKDAY_NAMED = re.compile(r"\b(sun|mon|tues|wednes|thurs|fri|satur)days?\b|\b(mon|tue|wed|thu|fri|sat|sun)\b")
_NAMED = r"sun|mon|tues|wednes|thurs|fri|satur"
_LONG_DATE = re.compile(
    rf"(?:\b({_NAMED})day,?\s+)?(?:the )?(?:{NUMBER} (?:of )?{MONTH}"
    rf"|{MONTH} {NUMBER}),? (20\d\d)\b(?:\s*\(({_NAMED})day\))?",
    re.IGNORECASE,
)


async def current(db: AsyncSession, user: CurrentUser) -> Calendar | None:
    document = await db.scalar(
        select(Document)
        .where(reader_scope(user), Document.metadata_json["category"].astext == CATEGORY)
        .order_by(Document.created_at.desc())
        .limit(1)
    )
    found = ((document.metadata_json.get("extraction") or {}).get("calendar") or []) if document else []
    return Calendar(document, {date.fromisoformat(day["date"]): day for day in found}) if document and found else None


# "Day after tomorrow" and "the day after friday".
_BESIDE = re.compile(
    r"\b(?:on )?(?:the )?day (?P<side>after|before) (?P<day>tomorrow|yesterday|today|(?:sun|mon|tues|wednes|thurs"
    r"|fri|satur)day)\b"
)


def with_weekday(message: str, today: date) -> str:
    """ "Classes on 28 december" asks for the classes of that weekday."""
    if re.search(r"\bexams?\b", message.lower()) or not _LESSONS.search(message.lower()):
        return message
    if beside := _BESIDE.search(message.lower()):
        near = day_named(beside["day"], today) or calendar_reader.weekday_named(beside["day"], today)
        if near:
            other = near + timedelta(1 if beside["side"] == "after" else -1)
            return _BESIDE.sub(f"on {other:%A}".lower(), message.lower(), count=1)
    day = day_named(message, today) if WHOLE_DATE.search(message.lower()) else None
    return WHOLE_DATE.sub(f"{day:%A}".lower(), message.lower(), count=1) if day else message


async def after_exams(
    db: AsyncSession, user: CurrentUser, found: Found, exam_type: str | None, message: str, today: date
) -> Found:
    """The exam schedules can be from last semester. Then the next dates of the calendar are the answer."""
    dates = find_dates(found.direct or "")
    if not dates or max(dates) >= today or (calendar := await current(db, user)) is None:
        return found
    kinds = {"midterm": ["mid"], "end_semester": ["end"]}.get(exam_type or "", ["mid", "end"] if not exam_type else [])
    said: list[str] = []
    evidence: list[Evidence] = []
    for kind in kinds:
        ahead = calendar_reader.exam_dates(calendar, kind, today, group_of(user.batch_year, today))
        if ahead is None or not ahead.direct:
            continue
        said.append(shifted(ahead.direct, len(evidence)))
        evidence += ahead.evidence
    if not said:
        return found
    said.append("The dates of the single papers aren't out yet.")
    if _NAMES_A_CLASS.search(message.lower()):
        # Someone who names a class may want the last schedule. Everyone else would take old dates for new ones.
        said.append(f"The last schedule, for comparison:\n\n{shifted(found.direct or '', len(evidence))}")
        return Found([*evidence, *found.evidence], direct="\n\n".join(said))
    return Found(evidence, direct="\n\n".join(said))


async def not_out_yet(db: AsyncSession, user: CurrentUser, found: Found, exam_type: str | None, today: date) -> Found:
    """No date of one paper is known. The start of these exams still helps."""
    kinds = {"midterm": ["mid"], "end_semester": ["end"], None: ["mid", "end"]}.get(exam_type, [])
    calendar = await current(db, user) if kinds and found.missing else None
    group = group_of(user.batch_year, today)
    dates = (calendar_reader.exam_dates(calendar, kind, today, group) for kind in kinds) if calendar else iter(())
    ahead = next((one for one in dates if one and one.direct), None)
    if ahead is None:
        return found
    ahead.direct = f"{found.missing}. {ahead.direct}"
    return ahead


def contradicted(text: str, calendar: Calendar | None) -> str | None:
    """What a written answer gets wrong about a date: its weekday, or whether it is a holiday."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+|;\s+", re.sub(r"\*|\[\d[\d, ]*\]", "", text)):
        found = list(_LONG_DATE.finditer(sentence))
        for match in found:
            days = find_dates(re.sub(r"\bthe\b", " ", match[0], flags=re.IGNORECASE))
            if not days:
                continue
            day, written = days[0], match[1] or match[7]
            if written and not f"{day:%A}".lower().startswith(written.lower()):
                return f"{say_date(day)} was given another weekday"
            known = calendar.days.get(day) if calendar else None
            if calendar is None or known is None or len(found) > 1:
                continue
            said = sentence.lower()
            off = re.search(r"\bholiday\b", said) and not re.search(r"\b(?:not|no|isn't|nor|whether|if)\b", said)
            works = re.search(r"\b(?:is|as) (?:a |an )?(?:regular |normal |instructional )?working day\b", said)
            if (off and not known["holiday"]) or (works and known["holiday"]):
                return f"the academic calendar says: {calendar.say(day)}"
    return None


async def asked_about(db: AsyncSession, user: CurrentUser, message: str, now: datetime) -> Found | None:
    """The answer to a question about the calendar alone. None when the message asks something else."""
    if len(message.split()) > 20:
        return None
    calendar = await current(db, user)
    return calendar_reader.answer(calendar, message, now, group_of(user.batch_year, now.date())) if calendar else None


_A_DATE = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th)? (?:of )?{MONTH}|{MONTH} \d{{1,2}}\b|\b\d{{1,2}}[/.-]\d{{1,2}}\b", re.I
)


async def for_class(
    db: AsyncSession, user: CurrentUser, message: str, today: date, weekdays: Sequence[str]
) -> tuple[date, Calendar, bool] | None:
    """The calendar for the date a timetable question means, when that day is not an ordinary one.

    The flag says that only a weekday was named, so the regular week may be all that was asked for."""
    text = message.lower()
    day, loose = day_named(message, today), False
    if day is None and len(weekdays) == 1 and _WEEKDAY_NAMED.search(text):
        number = [name.lower() for name in DAYS].index(weekdays[0])
        # No class has a regular Saturday, so "saturday timetable" can only mean the coming one.
        day, loose = today + timedelta((number - (today.weekday() + 1)) % 7 or 7), number != 6
    calendar = await current(db, user) if day else None
    if day is None or calendar is None or day not in calendar.days:
        return None
    known = calendar.days[day]
    group = group_of(user.batch_year, today)
    over = bool(group and calendar.counts and group not in (known.get("classes") or {}))
    asked = _IS_IT_OPEN.search(text) or _A_DATE.search(text)  # "Classes on 8 march" is told which day that is.
    special = known["holiday"] or known["notes"] or over or (not loose and asked)
    return (day, calendar, loose) if special else None


def add_to(
    found: Found, day: date, calendar: Calendar, loose: bool = False, classes: bool = True, group: str | None = None
) -> Found:
    """What the calendar says about the day goes in front of its classes or events."""
    if found.ask:
        return found
    said = calendar.say(day, classes, group)
    off = calendar.is_off(day)
    # "Their last class day is Saturday 3 April" needs the line of that day as well.
    named = [day, *(one for one in find_dates(said) if one in calendar.days)]
    sources = calendar.evidence(dict.fromkeys(named))
    first = len(found.evidence) + 1
    found.evidence = [*found.evidence, *sources]
    if found.missing and not found.direct:
        found.missing, found.final, found.direct = None, False, f"{found.missing}."
    if not found.direct:
        return found
    mark = "".join(f"[{number}]" for number in range(first, first + len(sources)))
    if loose:
        # "Friday timetable" means every Friday. What is special about the coming one is worth a line, and when it is
        # off, that is what counts most.
        coming = f"{said} {mark}"
        found.direct = f"{coming} On other {day:%A}s:\n\n{found.direct}" if off else f"{found.direct}\n\n{coming}"
        return found
    if classes and calendar_days.NO_CLASSES in said:
        # After the last class day, the week of the timetable doesn't count any more.
        found.evidence = sources
        found.direct = f"{said} {''.join(f'[{number}]' for number in range(1, len(sources) + 1))}"
        return found
    regular = " The regular timetable for that weekday is:" if classes and off else ""
    found.direct = f"{said} {mark}{regular}\n\n{found.direct}"
    return found
