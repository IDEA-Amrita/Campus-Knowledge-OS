"""Holidays and working days from the academic calendar."""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.processing.campus.calendar import describe_day, say_date
from app.processing.common.text_dates import find_dates
from app.schemas.auth import CurrentUser
from app.services.lookup_service import DAYS, Found, evidence_from
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

CATEGORY = "academic_calendar"
_MONTHS = "january february march april may june july august september october november december".split()
_MONTH = r"(jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*"
_NUMBER = r"(\d{1,2})(?:st|nd|rd|th)?"
_DATED = re.compile(rf"\b{_NUMBER} (?:of )?{_MONTH}\b(?! \d{{1,2}}\b)|\b{_MONTH} {_NUMBER}\b")
# The same with its year, and dates in numbers.
_WHOLE_DATE = re.compile(
    rf"(?:{_DATED.pattern})(?:,? 20\d\d\b)?|\b\d{{1,2}}[/.-]\d{{1,2}}[/.-]20\d\d\b|\b20\d\d-\d\d-\d\d\b"
)
# "Which day's timetable", "what day order" and "which timetable do we follow" ask about a date, not about one class.
_FOLLOWED = re.compile(
    r"\b(?:which|what|whose) (?:week ?)?days?(?:'?s)?\b|\bday order\b|\bfollow(?:s|ed|ing)?\b"
    r"|\b(?:which|whose) (?:time ?table|schedule|tt)\b|\b(?:is|are|will|any) (?:there )?(?:be )?(?:any )?class(?:es)?\b"
)
_ABOUT_A_DATE = re.compile(
    r"\b(?:which|what|whose|week|weekday|days?|day's|time|table|timetable|timtable|tt|schedule|order|is|are|it|will|be|the|on"
    r"|for|of|in|do|does|we|i|follow|follows|followed|following|to|used|use|date|normal|regular|working|college|campus"
    r"|university|holiday|leave|open|a|an|or|not|there|any|class|classes|have|has|calendar|academic|as|per|that|this|next"
    r"|coming|going|run|happen|happens|tell|me|please|pls|plz|bro|and|so|then|sun|mon|tue|wed|thu|fri|sat|sunday|monday"
    r"|tuesday|wednesday|thursday|friday|saturday|today|now|after|tomorrow|tomorow|tmrw|tmr|tmw|s)\b"
)
_TOMORROW = r"(?:tomorrow|tomorow|tmrw|tmr|tmw)"
_WEEKDAY = re.compile(r"\b(this |next |coming )?(sun|mon|tues?|wed(?:nes)?|thurs?|fri|satu?r?)(?:day)?\b")
_OFF = re.compile(
    r"\b(?:holidays?|leave|working day|day off|college (?:open|closed|there|working)"
    r"|(?:is|are) (?:the )?(?:college|campus|university) (?:open|closed|working)"
    r"|(?:class(?:es)?|college) (?:on )?(?:this |next |coming )?(?:[1-5](?:st|nd|rd|th) )?saturdays?"
    r"|(?:[1-5](?:st|nd|rd|th) )?saturday (?:is |a )*(?:working|leave|class|holiday))\b"
)
# Leave rules, holiday homework and the like are not questions about dates.
_OTHER = re.compile(r"\b(?:apply|application|form|policy|rules?|medical|how many|sanction|hostel|library|bus|mess)\b")
_NAMES_A_CLASS = re.compile(
    r"\b(?:last|previous|past|over)\b|\b20\d\d\b|\bbatch\b|\byears?\b|\bsem(?:ester)? ?\d"
    r"|\b(?:cse|ece|eee|mech|mee|cce|aie|cys|rai|elc|civil|cie|che|aee)\b"
)
_BEGINS = r"(?:(?:start|begin|commence)(?:s|ing|ed)?|open(?:s|ing|ed)?(?! (?:lab|elective)))"
_EVENTS: list[tuple[str, re.Pattern[str], re.Pattern[str]]] = [
    (name, re.compile(asked), re.compile(printed, re.IGNORECASE))
    for name, asked, printed in (
        ("midterm exams", r"\bmid[\s-]*(?:term|sem(?:ester)?)s?\b", r"\bmid ?term"),
        ("end semester exams", r"\bend[\s-]*sem(?:ester)?s?\b", r"\bend sem(?:ester)?(?: exam)? commencement"),
        (
            "last working day",
            r"\blast (?:instruction|working|class) day\b|\blast day of class(?:es)?\b"
            r"|\b(?:this |the |odd |even )?sem(?:ester)? (?:ends?|gets? over|finish(?:es)?)\b",
            r"\blast instruction",
        ),
        (
            "winter break",
            r"\b(?:winter|semester|sem|pongal) (?:break|vacation|holidays)\b|(?<!summer )\bvacations?\b",
            r"\bbreak\b",
        ),
        ("start of the even semester", r"\beven sem(?:ester)?\b", r"\bcommencement of even sem"),
        ("start of the odd semester", r"\bodd sem(?:ester)?\b", r"^commencement for"),
    )
]
_NUMBERED = re.compile(r"\bsem(?:ester)?\s*(\d)\b|\b(\d)(?:st|nd|rd|th) sem(?:ester)?\b")
_LESSONS = re.compile(r"\b(?:class(?:es)?|free|time\s?table|slots?|periods?|hours?|labs?)\b")
_MANY = re.compile(r"\b(?:list|all|any|next|upcoming|coming|which|what|when|holidays)\b")


@dataclass
class Calendar:
    document: Document
    days: dict[date, dict[str, Any]]

    def evidence(self, days: list[date]) -> list[Any]:
        """One source for each printed page."""
        pages: dict[int, list[str]] = {}
        for day in days:
            pages.setdefault(self.days[day]["page"], []).append(describe_day(self.days[day]))
        return [
            evidence_from(self.document, page, "Academic calendar", "\n".join(said)) for page, said in pages.items()
        ]


async def _calendar(db: AsyncSession, user: CurrentUser) -> Calendar | None:
    document = await db.scalar(
        select(Document)
        .where(reader_scope(user), Document.metadata_json["category"].astext == CATEGORY)
        .order_by(Document.created_at.desc())
        .limit(1)
    )
    found = ((document.metadata_json.get("extraction") or {}).get("calendar") or []) if document else []
    return Calendar(document, {date.fromisoformat(day["date"]): day for day in found}) if document and found else None


def day_named(message: str, today: date) -> date | None:
    """The one date a message names: today, tomorrow or "26 dec"."""
    text = message.lower()
    if re.search(rf"\bday after {_TOMORROW}\b", text):
        return today + timedelta(2)
    if re.search(rf"\b{_TOMORROW}\b", text):
        return today + timedelta(1)
    if re.search(r"\b(?:today|now)\b", text):
        return today
    if saturday := re.search(r"\b([1-5])(?:st|nd|rd|th) saturday\b", text):
        # The one of this month, or of the next when it is over.
        for ahead in range(62):
            day = today + timedelta(ahead)
            if day.weekday() == 5 and (day.day - 1) // 7 + 1 == int(saturday[1]):
                return day
    whole: list[date] = find_dates(text)
    if whole:
        return whole[0]  # A year that was typed counts.
    if found := _DATED.search(text):
        number, month = int(found[1] or found[4]), _month(found[2] or found[3])
        for year in (today.year, today.year + 1):
            try:
                day = date(year, month, number)
            except ValueError:
                continue
            # A date long past means the one still to come.
            if day >= today - timedelta(60):
                return day
    return None


def with_weekday(message: str, today: date) -> str:
    """ "Classes on 28 december" asks for the classes of that weekday."""
    if re.search(r"\bexams?\b", message.lower()) or not _LESSONS.search(message.lower()):
        return message
    day = day_named(message, today) if _WHOLE_DATE.search(message.lower()) else None
    return _WHOLE_DATE.sub(f"{day:%A}".lower(), message.lower(), count=1) if day else message


def _month(name: str) -> int:
    return next(number for number, full in enumerate(_MONTHS, 1) if full.startswith(name[:3]))


def _why(day: dict[str, Any]) -> str:
    """ "Holiday - Christmas" and "Janmashtami - Holiday" are both named after the day."""
    return re.sub(r"\s*-?\s*holiday\s*-?\s*", "", day["status"], flags=re.IGNORECASE).strip(" -")


_FOLLOWS_NOTE = re.compile(r"\b(?:Mon|Tues|Wednes|Thurs|Fri)day['\u2019]s\b(?:\s*Time\s?table)?", re.IGNORECASE)


def _say(day: date, known: dict[str, Any], timetable: bool = False) -> str:
    name = say_date(day)
    if known["holiday"]:
        return f"{name} is a holiday{f' ({why})' if (why := _why(known)) else ''}."
    if re.search(r"\bbreak\b", known["notes"], re.IGNORECASE):
        return f"{name} is in the {known['notes'].lower()}."
    said = f"{name} is a working day"
    if known["follows"]:
        more = _FOLLOWS_NOTE.sub(" ", known["notes"]).strip(" /-,.")
        return f"{said}. It follows {known['follows']}'s timetable.{f' The calendar notes: {more}.' if more else ''}"
    if timetable:
        notes = f" The calendar notes: {known['notes']}." if known["notes"] else ""
        if day.weekday() < 5:
            return f"{said}. It follows the regular {day:%A} timetable.{notes}"
        return f"{said}, but the calendar doesn't say which day's timetable it follows.{notes}"
    return f"{said}. The calendar notes: {known['notes']}." if known["notes"] else f"{said}."


_SPELT = {"deepavali": "diwali", "xmas": "christmas", "new year": "newyear", "good friday": "goodfriday"}
_NO_NAMES = {"first", "begins", "campus", "level", "pooja", "tamil", "jayanthi", "celeberations", "day"}


def _holiday_called(text: str, calendar: Calendar, today: date) -> date | None:
    """The day of "christmas leave?" or "when is republic day"."""
    asks = _OFF.search(text) or re.search(r"\bwhen\b|\bwhich day\b|\bdate\b", text)
    if not asks or re.search(r"\b(?:holidays|break|vacation|celebrations?|quiz|exams?|class(?:es)?)\b", text):
        return None

    def spelt(words: str) -> str:
        for written, name in _SPELT.items():
            words = words.replace(written, name)
        return words

    text, fitting = spelt(text), []
    for day, known in calendar.days.items():
        names = re.findall(r"[a-z]{3,}", spelt(_why(known).lower())) if known["holiday"] else []
        if any(re.search(rf"\b{name}\b", text) for name in names if name not in _NO_NAMES):
            # "Diwali" is the day itself and not its eve, and "new year" is not the Tamil one.
            fitting.append((sum(name not in text for name in names), day < today, day))
    return min(fitting)[2] if fitting else None


def _event(text: str) -> tuple[str, re.Pattern[str]] | None:
    """The kind of date asked for. Exam dates of a course are in the exam schedules, which say more."""
    starts = re.search(rf"\b{_BEGINS}\b", text)
    if not starts and not re.search(r"\b(?:when|date|dates|till when|how long)\b", text):
        return None
    for name, asked, printed in _EVENTS:
        exams = name.endswith("exams")
        if asked.search(text) and (starts or not exams or re.search(rf"\b(?:in|of) {_MONTH}\b", text)):
            return name, printed
    if starts and (number := _NUMBERED.search(text)):
        return _named_event(
            "start of the odd semester" if int(number[1] or number[2]) % 2 else "start of the even semester"
        )
    return None


def _named_event(name: str) -> tuple[str, re.Pattern[str]]:
    return next((label, printed) for label, _, printed in _EVENTS if label == name)


def _dates(calendar: Calendar, name: str, printed: re.Pattern[str], text: str, today: date) -> Found | None:
    days = [day for day, known in calendar.days.items() if printed.search(known["notes"])]
    if month := re.search(rf"\b(?:in|of) {_MONTH}\b", text):
        days = [day for day in days if day.month == _month(month[1])]
    shown = [day for day in days if day >= today] or days
    if not shown:
        return None
    if name == "winter break":
        shown = list(dict.fromkeys([shown[0], shown[-1]]))
    evidence = calendar.evidence(shown)
    places = {page: number for number, page in enumerate(dict.fromkeys(calendar.days[d]["page"] for d in shown), 1)}
    lines = [f"- {say_date(d)}: {calendar.days[d]['notes']} [{places[calendar.days[d]['page']]}]" for d in shown]
    if name == "winter break":
        mark = f"[{places[calendar.days[shown[0]]['page']]}]"
        said = f"The winter break is from {say_date(shown[0])} to {say_date(shown[-1])}. {mark}"
        return Found(evidence, direct=said, settled=True)
    intro = f"The academic calendar gives {'this date' if len(shown) == 1 else 'these dates'} for the {name}:"
    return Found(evidence, direct=f"{intro}\n\n" + "\n".join(lines), settled=True)


async def after_exams(
    db: AsyncSession, user: CurrentUser, found: Found, exam_type: str | None, message: str, today: date
) -> Found:
    """The exam schedules can be from last semester. Then the next dates of the calendar are the answer."""
    dates = find_dates(found.direct or "")
    if not dates or max(dates) >= today or (calendar := await _calendar(db, user)) is None:
        return found
    kinds = {"midterm": ["midterm exams"], "end_semester": ["end semester exams"]}.get(
        exam_type or "", ["midterm exams", "end semester exams"] if exam_type is None else []
    )
    said: list[str] = []
    evidence: list[Evidence] = []
    for kind in kinds:
        ahead = _dates(calendar, *_named_event(kind), "", today)
        if ahead is None or not ahead.direct or max(find_dates(ahead.direct)) < today:
            continue
        said.append(_shifted(ahead.direct, len(evidence)))
        evidence += ahead.evidence
    if not said:
        return found
    said.append("The dates of the single papers aren't out yet.")
    if _NAMES_A_CLASS.search(message.lower()):
        # Someone who names a class may want the last schedule. Everyone else would take old dates for new ones.
        said.append(f"The last schedule, for comparison:\n\n{_shifted(found.direct or '', len(evidence))}")
        return Found([*evidence, *found.evidence], direct="\n\n".join(said))
    return Found(evidence, direct="\n\n".join(said))


async def not_out_yet(db: AsyncSession, user: CurrentUser, found: Found, exam_type: str | None, today: date) -> Found:
    """No date of one paper is known. The start of these exams still helps."""
    kind = {"midterm": "midterm exams", "end_semester": "end semester exams"}.get(exam_type or "")
    calendar = await _calendar(db, user) if kind and found.missing else None
    ahead = _dates(calendar, *_named_event(kind), "", today) if calendar and kind else None
    if ahead is None or max(find_dates(ahead.direct or ""), default=today) < today:
        return found
    ahead.direct = f"{found.missing}. {ahead.direct}"
    return ahead


def _shifted(text: str, by: int) -> str:
    return re.sub(r"\[(\d+)\]", lambda mark: f"[{int(mark[1]) + by}]", text)


def _asks_what_follows(text: str) -> bool:
    """Whether a message asks what kind of day a date is, and nothing else, such as the classes of one section."""
    rest = _WHOLE_DATE.sub(" ", text.replace("\u2019", "'"))
    if rest == text and not re.search(rf"\b(?:{_TOMORROW}|today)\b", text) and not _WEEKDAY.search(text):
        return False
    return bool(_FOLLOWED.search(rest)) and not re.search(r"[a-z0-9]", _ABOUT_A_DATE.sub(" ", rest))


async def current(db: AsyncSession, user: CurrentUser) -> Calendar | None:
    return await _calendar(db, user)


_LONG_DATE = re.compile(
    rf"(?:\b(sun|mon|tues|wednes|thurs|fri|satur)day,?\s+)?"
    rf"(?:the )?(?:{_NUMBER} (?:of )?{_MONTH}|{_MONTH} {_NUMBER}),? (20\d\d)\b"
    r"(?:\s*\((sun|mon|tues|wednes|thurs|fri|satur)day\))?",
    re.IGNORECASE,
)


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
            if known is None or len(found) > 1:
                continue
            said = sentence.lower()
            off = re.search(r"\bholiday\b", said) and not re.search(r"\b(?:not|no|isn't|nor|whether|if)\b", said)
            works = re.search(r"\b(?:is|as) (?:a |an )?(?:regular |normal |instructional )?working day\b", said)
            if (off and not known["holiday"]) or (works and known["holiday"]):
                return f"the academic calendar says: {_say(day, known)}"
    return None


async def asked_about(db: AsyncSession, user: CurrentUser, message: str, today: date) -> Found | None:
    """Whether a day is off, or which days are. None when the message asks something else."""
    text = message.lower()
    if _OTHER.search(text) or len(text.split()) > 14:
        return None
    if re.search(r"\bsummer (?:break|vacations?|holidays?|leave)\b", text):
        calendar = await _calendar(db, user)
        exams = _dates(calendar, *_named_event("end semester exams"), "", today) if calendar else None
        if calendar is None:
            return None
        if exams is None:
            return Found(missing="The academic calendar doesn't print a summer vacation", final=True)
        exams.direct = f"The academic calendar doesn't print a summer vacation. {exams.direct}"
        return exams
    calendar = await _calendar(db, user)
    called = _holiday_called(text, calendar, today) if calendar else None
    if calendar and called and re.search(r"\bafter\b", text):
        named = [day for day, known in calendar.days.items() if day > called and known["holiday"] and _why(known)]
        called = min(named, default=None)
    if calendar and called:
        was = f"{_say(called, calendar.days[called])} [1]"
        was = was.replace(" is a ", " was a ", 1) if called < today else was
        return Found(calendar.evidence([called]), direct=was, settled=True)
    if printed := _event(text):
        calendar = await _calendar(db, user)
        return _dates(calendar, *printed, text, today) if calendar else None
    follows = _asks_what_follows(text)
    if not follows and not _OFF.search(text):
        return None
    calendar = await _calendar(db, user)
    if calendar is None:
        return None
    day = day_named(message, today)
    weekday = _WEEKDAY.search(text)
    if day is None and weekday:
        number = next(place for place, name in enumerate(DAYS) if name.lower().startswith(weekday[2][:3]))
        day = today + timedelta((number - (today.weekday() + 1)) % 7 or 7)
    if day is not None:
        if day not in calendar.days:
            first, last = min(calendar.days), max(calendar.days)
            if first <= day <= last:
                return None
            covers = f"The academic calendar I have runs from {say_date(first)} to {say_date(last)}"
            return Found(missing=f"{covers}, so it doesn't include {say_date(day)}", final=True)
        return Found(calendar.evidence([day]), direct=f"{_say(day, calendar.days[day], follows)} [1]", settled=True)
    if not _MANY.search(text):
        return None
    month = re.search(rf"\b(?:in|of|for|during) {_MONTH}\b", text)
    ahead = [day for day in calendar.days if day >= today]
    if month:
        ahead = [day for day in ahead if day.month == _month(month[1])]
    elif "this month" in text:
        ahead = [day for day in ahead if (day.year, day.month) == (today.year, today.month)]
    named = [day for day in ahead if calendar.days[day]["holiday"] and _why(calendar.days[day])]
    single = re.search(r"\bnext holiday\b", text)
    # A break is printed as a note on each of its days.
    pause = [] if single else [day for day in ahead if re.search(r"\bbreak\b", calendar.days[day]["notes"].lower())]
    if not named and not pause:
        return None
    shown = named[:1] if single else sorted({*named[:15], *pause[:1], *pause[-1:]})
    evidence = calendar.evidence(shown)
    places = {page: number for number, page in enumerate(dict.fromkeys(calendar.days[d]["page"] for d in shown), 1)}
    lines = [
        f"- {say_date(d)}: {_why(calendar.days[d])} [{places[calendar.days[d]['page']]}]"
        for d in shown
        if d not in pause
    ]
    if pause:
        about, page = calendar.days[pause[0]]["notes"], places[calendar.days[pause[0]]["page"]]
        lines.append(f"- {say_date(pause[0])} to {say_date(pause[-1])}: {about} [{page}]")
    intro = "The next named holiday is:" if single else "These holidays are ahead:"
    if month:
        intro = f"Holidays in {_MONTHS[_month(month[1]) - 1].capitalize()}:"
    more = "Sundays and some Saturdays are off as well."
    return Found(evidence, direct=f"{intro}\n\n" + "\n".join(lines) + f"\n\n{more}", settled=True)


async def for_class(db: AsyncSession, user: CurrentUser, message: str, today: date) -> tuple[date, Calendar] | None:
    """The calendar for the date a timetable question names, when that day is not an ordinary one."""
    day = day_named(message, today)
    calendar = await _calendar(db, user) if day else None
    if day is None or calendar is None or day not in calendar.days:
        return None
    known = calendar.days[day]
    return (day, calendar) if known["holiday"] or known["notes"] else None


def add_to(found: Found, day: date, calendar: Calendar, classes: bool = True) -> Found:
    """What the calendar says about the day goes in front of its classes or events."""
    said = _say(day, calendar.days[day])
    if found.ask:
        return found
    found.evidence = [*found.evidence, *calendar.evidence([day])]
    if found.missing and not found.direct:
        found.missing, found.final, found.direct = None, False, f"{found.missing}."
    regular = " The regular timetable for that weekday is:" if classes and calendar.days[day]["holiday"] else ""
    if found.direct:
        found.direct = f"{said} [{len(found.evidence)}]{regular}\n\n{found.direct}"
    return found
