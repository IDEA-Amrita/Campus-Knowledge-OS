"""A day or a week as a whole: "what is there tomorrow" and "what is coming up"."""

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.processing.campus.calendar import say_date
from app.schemas.auth import CurrentUser
from app.services import calendar_service, class_service, event_service
from app.services.calendar_days import Calendar, group_of
from app.services.calendar_service import WHOLE_DATE
from app.services.lookup_service import Found, shifted

_OPEN = re.compile(r"\b(?:what|anything|agenda|schedule|plans?|programme|program|overview|my day)\b")
_FILLER = set(
    """a about agenda all am any anything at campus coming college day do does for give going happening happens have i
    in is it me my of on our overview plan plans planned program programme schedule scheduled should show special
    tell the there this today tomorrow up us we what will with be are day's lined else""".split()
)
_DAY = re.compile(
    r"\b(?:the )?day after tomorrow\b|\b(?:today|tomorrow|tonight)(?:'s)?\b"
    r"|\b(?:this |next |coming |on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day(?:'s)?\b"
)


def asks(message: str, today: date) -> date | None:
    """The day that is asked about as a whole. A message about classes, tests or anything else names no such day."""
    text = " ".join(re.sub(r"[?!,]|\.(?!\d\d)", " ", message.lower()).split())
    if len(text.split()) > 12 or not _OPEN.search(text):
        return None
    plain = WHOLE_DATE.sub(" ", _DAY.sub(" ", text))
    if plain == text or any(word not in _FILLER for word in re.findall(r"[a-z']+|\d+", plain)):
        return None
    return class_service.day_in(text, today)


_WEEK = re.compile(r"\b(?:this|next|coming|the|my) week\b|\bcoming up\b|\bupcoming\b|\bnext (?:two|2) weeks\b")
_ABOUT_A_WEEK = _FILLER - {"schedule", "programme", "program", "scheduled"} | set(
    "important next new ahead soon happen".split()
)
_AHEAD = 13  # Days, when no week is named.
_BREAK = 4  # So many days off in a row are one line.


def asks_week(message: str, today: date) -> tuple[date, date, str] | None:
    """The days of "what do i have this week" and "what is coming up"."""
    text = " ".join(re.sub(r"[?!,]|\.(?!\d\d)", " ", message.lower()).split())
    if len(text.split()) > 12 or not _OPEN.search(text) or not _WEEK.search(text):
        return None
    if any(word not in _ABOUT_A_WEEK for word in re.findall(r"[a-z']+|\d+", _WEEK.sub(" ", text))):
        return None
    return class_service._window(text, today) or (today, today + timedelta(_AHEAD), "in the next two weeks")


async def week(db: AsyncSession, user: CurrentUser, asked: tuple[date, date, str]) -> Found:
    """What is posted for these days, the days that differ from the regular timetable, and the events."""
    starts, ends, said = asked
    calendar = await calendar_service.current(db, user)
    blocks: list[str] = []
    evidence: list[Any] = []
    whose = "your class" if user.role == "student" else "the classes you can see"
    for heading, (lines, sources) in (
        (f"Posted for {whose}:", await class_service.between(db, user, starts, ends)),
        ("Days that differ from the regular timetable:", _changed(calendar, user, starts, ends)),
        ("Events:", await event_service.between(db, starts, ends)),
    ):
        if lines:
            blocks.append(f"{heading}\n\n{shifted(chr(10).join(lines), len(evidence))}")
            evidence += sources
    noted = {"tool": "class_updates", "starts": str(starts), "ends": str(ends), "said": said}
    choices = ["Show my timetable"] if user.section else []
    if not blocks:
        nothing = f"Nothing is posted for {whose} {said}, and the calendar has no day off then"
        return Found(missing=nothing, final=True, noted=noted, choices=choices)
    opening = f"This is what I know {said}, until {say_date(ends)}:"
    return Found(evidence, direct="\n\n".join([opening, *blocks]), computed=True, noted=noted, choices=choices)


def _changed(calendar: Calendar | None, user: CurrentUser, starts: date, ends: date) -> tuple[list[str], list[Any]]:
    """Holidays, breaks and days that follow the timetable of another day, as the lines of a list."""
    if calendar is None:
        return [], []
    group = group_of(user.batch_year, starts)
    said: list[tuple[date, str]] = []
    day = starts
    while day <= ends:
        if day not in calendar.days:
            day += timedelta(1)
            continue
        off = calendar.is_off(day)
        last = calendar.around(day)[1] if off else day
        if (last - day).days >= _BREAK:
            said.append((day, f"There are no classes from {say_date(day)} to {say_date(last)}."))
        elif (off and day.weekday() < 5) or calendar.days[day]["follows"]:
            said.append((day, calendar.say(day, group=group)))
            last = day
        else:
            last = day
        day = last + timedelta(1)
    lines = [f"- {text} [{number}]" for number, (_, text) in enumerate(said, 1)]
    return lines, [calendar.evidence([day])[0] for day, _ in said]


async def with_the_rest(db: AsyncSession, user: CurrentUser, day: date, classes: Found) -> Found:
    """The classes of the day, followed by what is posted and announced for it."""
    for heading, (lines, evidence) in (
        ("Posted for your class:", await class_service.on_day(db, user, day)),
        ("Events:", await event_service.on_day(db, day)),
    ):
        if lines:
            listed = shifted("\n".join(lines), len(classes.evidence))
            classes.direct = f"{classes.direct}\n\n{heading}\n\n{listed}"
            classes.evidence = [*classes.evidence, *evidence]
            classes.computed = True
    return classes
