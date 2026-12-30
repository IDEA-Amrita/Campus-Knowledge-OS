"""How many classes are ahead until a day, counted by the calendar and the timetable that each day follows.

Every word has to be recognised, as in the other readers. Anything else is left to them.
"""

import re
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.processing.campus.calendar import say_date
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services import calendar_service
from app.services.calendar_days import Calendar, group_of
from app.services.calendar_reader import dated
from app.services.lookup_service import DAYS, Found
from app.services.timetable_service import Week, class_of, table

_COUNTS = re.compile(r"\b(?:how many|number of|no\.? of|count of|total(?: number of)?)\b")
_LESSONS = re.compile(r"\b(?:class(?:es)?|lectures?|periods?|sessions?|labs?|(?:class|lecture) hours?|hours?)\b")
_UNTIL = re.compile(r"\b(?:till|until|untill|up ?to|before|by)\b(?: (?:the|my|our))? (?P<end>.+)$")
_AHEAD = re.compile(r"\b(?:left|remaining|remain|more|ahead|still|rest|pending|to go)\b")
# "How many classes are left today" and "how many class days are left" have readers of their own.
_NOT_THIS = re.compile(r"\b(?:today|tomorrow|now|week|weeks|days?|missed?|attend\w*|skip|bunk|free|section|credits?)\b")
_THEORY = re.compile(r"\b(?:theory|lectures?)\b")
_LABS = re.compile(r"\blabs?\b")
_WORDS = set(
    """are is there will be do does did we i have has having get got of for in on at the a an my our us to and that what
    which it its this semester sem year please tell me show give find going happen conducted held take taken
    then now total number count""".split()
)
_OF_THE_EXAM = re.compile(r"\b(?:starts?|begins?|commences?|exams?|examinations?|comes?)\b")


async def asked_about(db: AsyncSession, user: CurrentUser, message: str, now: datetime) -> Found | None:
    """ "How many os classes are left before the mid sem"."""
    text = " ".join(re.sub(r"[?!,;]|:(?!\d\d)", " ", message.lower()).split()).strip(" .")
    until = _UNTIL.search(text)
    front = text[: until.start()] if until else text
    if not (_COUNTS.search(front) and _LESSONS.search(front)) or not (until or _AHEAD.search(front)):
        return None
    if _NOT_THIS.search(front) or not (user.department_code and user.batch_year and user.section):
        return None
    calendar = await calendar_service.current(db, user)
    weeks, _ = await class_of(db, user, Lookup(tool="timetable"), now.date())
    if calendar is None or not weeks:
        return None
    week, group = weeks[0], group_of(user.batch_year, now.date())
    asks_labs, theory = _LABS.search(front) is not None, _THEORY.search(front) is not None
    rest = _AHEAD.sub(" ", _LESSONS.sub(" ", _COUNTS.sub(" ", front)))
    course = " ".join(word for word in re.findall(r"[a-z0-9&+']+", rest) if word not in _WORDS)
    if course and not week.matching(course):
        return None
    end = dated(calendar, _OF_THE_EXAM.sub(" ", until["end"]) if until else "last class day", now.date(), group)
    if end is None or end[1] <= now.date():
        return None
    return _count(week, calendar, group, course, end, now, until is None, asks_labs, theory)


def _count(
    week: Week,
    calendar: Calendar,
    group: str | None,
    course: str,
    end: tuple[str, date],
    now: datetime,
    inclusive: bool,
    labs: bool,
    theory: bool,
) -> Found | None:
    name, limit = end
    days = [day for day in calendar.class_days(group, now.date(), limit) if inclusive or day < limit]
    asked = week.matching(course) if course else [item for item in week.classes if item.course_code]
    asked = [item for item in asked if (item.is_lab or not labs) and not (item.is_lab and theory)]
    if not asked:
        return None
    follows: dict[int, list[date]] = {}
    held: dict[int, int] = {}
    lectures = in_labs = 0
    for day in days:
        followed = calendar.days[day]["follows"]
        weekday = DAYS.index(followed) if followed else (day.weekday() + 1) % 7
        items = {(item.starts_at, item.is_lab) for item in asked if item.weekday == weekday}
        if day == now.date():
            items = {one for one in items if one[0] > now.time()}
        follows.setdefault(weekday, []).append(day)
        held[weekday] = held.get(weekday, 0) + len(items)
        lectures += sum(not is_lab for _, is_lab in items)
        in_labs += sum(is_lab for _, is_lab in items)
    total = lectures + in_labs
    title = re.split(r" \(Lab\)| \u2013 ", asked[0].title)[0] if course else ""
    kinds = [f"{lectures} lecture{'s' * (lectures != 1)}"] if lectures and in_labs else []
    kinds += [f"{in_labs} lab{'s' * (in_labs != 1)}"] if kinds else []
    noun = "lab" if in_labs and not lectures else "class"
    what = f"{title} {noun}".strip() + (("" if total == 1 else "s") if noun == "lab" else ("" if total == 1 else "es"))
    split = f" ({' and '.join(kinds)})" if kinds else ""
    until = f"up to {name}, {say_date(limit)}" if inclusive else f"before {name} on {say_date(limit)}"
    if name.lower().removeprefix("next ").strip() in say_date(limit).lower():
        until = f"{'up to' if inclusive else 'before'} {say_date(limit)}"  # "Before Monday" names the day already.
    sources = week.sources(asked, [f"{title or 'All'} classes counted until {limit}", *map(week.line, asked)])
    # The calendar prints a page for each month, and the first and the last day show the span.
    shown = [days[0], *([limit] if limit in calendar.days else []), days[-1]] if days else [limit]
    sources += calendar.evidence(dict.fromkeys(shown))
    marks = "".join(f"[{number}]" for number in range(1, len(sources) + 1))
    lines = [f"{week.who} has **{total} {what}**{split} left {until}. {marks}"]
    rows = [
        [f"**{DAYS[weekday]}**", str(len(follows[weekday])), str(held[weekday])]
        for weekday in sorted(follows)
        if held[weekday]
    ]
    if rows:
        kind = "labs" if noun == "lab" else "classes"
        lines += ["", *table(["Timetable of", "Days left", f"{title or 'All'} {kind}"], rows)]
    lines += ["", "Holidays are left out, and a working Saturday counts with the timetable it follows."]
    exams = [event for event in calendar.events if event.kind == "mid" and group in event.groups]
    exams = [event for event in exams if now.date() < event.day < limit]
    if exams:
        lines[-1] += (
            f" The calendar counts the days of the midterm exams from {say_date(exams[0].day)} as class days too, so "
            "some of these classes may not be held."
        )
    return Found(sources, direct="\n".join(lines), settled=True, computed=True)
