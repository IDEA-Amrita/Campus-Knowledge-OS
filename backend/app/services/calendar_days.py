"""The academic calendar as records: its days, the statements printed for them, and sentences about them."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property
from typing import Any

from app.models import Document
from app.processing.campus.calendar import OTHER_FIRST_YEARS, describe_day, say_date
from app.services.lookup_service import evidence_from, listed

MONTHS = "january february march april may june july august september october november december".split()
GROUPS = {
    "1": "first years",
    OTHER_FIRST_YEARS: "first years of the M.Tech, M.Sc and B.Sc programmes",
    "2": "second years",
    "3": "third years",
    "4": "final years",
}
BREAK = re.compile(r"\bbreak\b", re.IGNORECASE)
CELEBRATION = re.compile(r"\bcele\w*r\w*tions?\b|\bculturals?\b|\bfeast\b", re.IGNORECASE)
# What students write, and what the calendar prints.
_CALLED = (
    (r"new ?year(?:'?s)?(?: day)?", "newyear"),
    (r"good ?friday", "goodfriday"),
    (r"talent ?search", "talentsearch"),
    (r"alumni day|alumni meet", "alumni"),
    (r"x-?mas", "christmas"),
    (r"deepa?vali|divali", "diwali"),
    (r"bakr\w*(?: eid)?|bakri eid|eid[ -](?:ul|al)[ -]a[dz]ha", "bakrid"),
    (r"ram[a-z]*[dz]h?an|eid(?:[ -](?:ul|al)[ -]fitr)?", "ramzan"),
    (r"(?:maha ?)?s[h]?iva?ra?th?ri|(?:maha ?)?shivaratri", "sivarathri"),
    (r"muharr?am", "muharam"),
    (r"thai ?poo?sam", "thaipoosam"),
    (r"(?:ma+t+u|ka+num) pongal", "uzhavar"),
    (r"puthandu", "tamil newyear"),
    (r"(?:sri )?krishna ?(?:jayant\w+|ashtami)|janm?ashtami", "janmashtami"),
    (r"vinaya\w+(?: chat\w+)?|gan(?:esh|apathi)a?(?: chat\w+)?", "ganesh"),
    (r"dus+eh?ra|dasara|vijaya ?dasa?h?mi", "vijayadashami"),
    (r"navar?at[h]?ri", "navarathri"),
    (r"(?:saras\w+|ayudh?a)(?: pooja| puja)?", "ayudha"),
    (r"(?:milad|meelad)(?:[ -]\w{1,2})?(?:[ -]nabi)?", "milad"),
    (r"amma'?s? (?:birthday|jayant\w+)", "amma"),
    (r"gandhi jayant\w+", "gandhi"),
    (r"mahav\w+ jayant\w+", "mahavir"),
    (r"republic day", "republic"),
    (r"independence day", "independence"),
    (r"amritotsava?m?", "amritotsavam"),
    (r"guru (?:poornima|purnima)", "guru"),
)
CALLED = tuple((re.compile(rf"\b(?:{asked})\b"), name) for asked, name in _CALLED)
# Words of the printed names that say nothing about which one is meant.
_NO_NAMES = set(
    "holiday first begins campus level pooja jayanthi celebration celebrations culturals feast day eve chaturthi "
    "thirunal nabi poornima saraswati newyears break winter vacation timetable".split()
)
FOLLOWS_NOTE = re.compile(r"\b(?:Mon|Tues|Wednes|Thurs|Fri)day['\u2019]s\b(?:\s*Time\s?table)?", re.IGNORECASE)

# A note can hold several statements, each for its own years of study.
_STATEMENTS = re.compile(
    r"(?P<end>End Sem(?:ester)?(?: Exam)?(?: commencement)?)|(?P<mid>Mid ?Term(?: Exam(?:ination)?s?)?)"
    r"|(?P<last>Last Instruction Day)|(?P<start>Commencement)",
    re.IGNORECASE,
)
_YEAR_WORD = r"(?:first|second|third|I{1,3})(?: ?& ?I{1,3})? ?(?:year|yr)"
_LAW_SCHOOL = (
    re.compile(r"\bAISL(?: I{1,3} ?Yr(?: ?& ?I{1,3} ?Yr)?)", re.IGNORECASE),
    re.compile(rf"\b{_YEAR_WORD} AISL\b|\bAISL\b", re.IGNORECASE),
)
KINDS = {
    "mid": "midterm exams",
    "end": "end semester exams",
    "last": "last instruction day",
    "start": "start of the semester",
}


@dataclass(frozen=True)
class Event:
    day: date
    kind: str
    groups: frozenset[str]
    text: str
    even: bool = False  # The start of an even semester.


def kind_is_even(text: str) -> bool:
    return re.search(r"\beven sem", text, re.IGNORECASE) is not None


def _groups_in(text: str) -> frozenset[str]:
    """The years of study a statement is for. The law school has its own exams, and nobody else's."""
    for law_school in _LAW_SCHOOL:
        text = law_school.sub(" ", text)
    found = set[str]()
    if re.search(r"\bhigher\b", text, re.IGNORECASE):
        found |= {"2", "3", "4"}
    for group, pattern in (("4", r"\bfinal\b|\bIV\b"), ("3", r"\bthird\b|\bIII\b"), ("2", r"\bsecond\b|\bII\b")):
        if re.search(pattern, text, re.IGNORECASE):
            found.add(group)
    if re.search(r"\bfirst\b|\bI ?(?:year|yr)\b", text, re.IGNORECASE):
        others = re.search(r"\bInt\b|\bB\.?Sc|\bM\.? ?Tech|\bM\.?Sc", text, re.IGNORECASE)
        own = re.search(r"\bB\.? ?Tech|\bASC\b|\bASE\b|\bASAI\b", text, re.IGNORECASE)
        if others or not own:
            found.add(OTHER_FIRST_YEARS)
        if own or not others:
            found.add("1")
    return frozenset(found)


def _names_in(printed: str) -> set[str]:
    """ "Holiday - Tamil New year" as {"tamil", "newyear"}."""
    text = CELEBRATION.sub(" ", printed.lower().replace("\u2019", "'"))
    for pattern, name in CALLED:
        text = pattern.sub(f" {name} ", text)
    return {word for word in re.findall(r"[a-z]{4,}", text)} - _NO_NAMES


NO_CLASSES = "have no classes then"


@dataclass
class Calendar:
    document: Document
    days: dict[date, dict[str, Any]]

    def evidence(self, days: Iterable[date]) -> list[Any]:
        """One source for each printed page."""
        pages: dict[int, list[str]] = {}
        for day in days:
            pages.setdefault(self.days[day]["page"], []).append(describe_day(self.days[day]))
        return [
            evidence_from(self.document, page, "Academic calendar", "\n".join(said)) for page, said in pages.items()
        ]

    @property
    def first(self) -> date:
        return min(self.days)

    @property
    def last(self) -> date:
        return max(self.days)

    @cached_property
    def counts(self) -> bool:
        """Whether the calendar numbers the class days of each year of study."""
        return any(day.get("classes") for day in self.days.values())

    @cached_property
    def events(self) -> list[Event]:
        found = []
        for day, known in sorted(self.days.items()):
            parts = list(_STATEMENTS.finditer(known["notes"]))
            for part, following in zip(parts, [*parts[1:], None], strict=False):
                about = known["notes"][part.end() : following.start() if following else None]
                even = kind_is_even(about)
                about = re.sub(
                    r"^\s*(?:of (?:even|odd) sem\w*|commences)|\bcommences$", " ", about, flags=re.IGNORECASE
                )
                about = " ".join(FOLLOWS_NOTE.sub(" ", about).replace(" ,", ",").split()).strip(" -,/")
                about = re.sub(r"^for ", "", about)
                found.append(Event(day, str(part.lastgroup), _groups_in(about), about, even))
        return found

    @cached_property
    def names(self) -> dict[date, set[str]]:
        """The names printed for each day: holidays and celebrations, but not exams."""
        found = {}
        for day, known in self.days.items():
            printed = known["status"] if known["holiday"] else FOLLOWS_NOTE.sub(" ", known["notes"])
            if not _STATEMENTS.search(printed) and (names := _names_in(printed)):
                found[day] = names
        return found

    def printed(self, day: date) -> str:
        """What the calendar calls the day, without the weekday whose classes are held."""
        known = self.days[day]
        text = why_off(known) if known["holiday"] else FOLLOWS_NOTE.sub(" ", known["notes"]).strip(" /-,.")
        text = re.sub(r"\b[Cc]ele\w*r\w*tion", "Celebration", text)  # Printed with several slips.
        return " ".join(text.split())

    def is_off(self, day: date) -> bool:
        """No classes for anybody: a holiday or a day of a break."""
        known = self.days[day]
        return bool(known["holiday"] or BREAK.search(known["notes"]))

    def around(self, day: date) -> tuple[date, date]:
        """The days without classes that this one belongs to."""
        first = last = day
        while first - timedelta(1) in self.days and self.is_off(first - timedelta(1)):
            first -= timedelta(1)
        while last + timedelta(1) in self.days and self.is_off(last + timedelta(1)):
            last += timedelta(1)
        return first, last

    def class_days(self, group: str | None, first: date | None = None, last: date | None = None) -> list[date]:
        asked = [day for day in sorted(self.days) if (first or day) <= day <= (last or day)]
        if group and self.counts:
            return [day for day in asked if group in (self.days[day].get("classes") or {})]
        return [day for day in asked if not self.is_off(day)]

    def say(self, day: date, timetable: bool = False, group: str | None = None) -> str:
        """One day in words. The year of study matters after its last class day."""
        known, name = self.days[day], say_date(day)
        if known["holiday"]:
            return f"{name} is a holiday{f' ({why})' if (why := why_off(known)) else ''}."
        if BREAK.search(known["notes"]):
            return f"{name} is in the {known['notes'].lower()}, so there are no classes."
        said = f"{name} is a working day"
        if group and self.counts and group not in (known.get("classes") or {}):
            return f"{said}, but {GROUPS[group]} {NO_CLASSES}. {self._why_no_classes(day, group)}".strip()
        notes = f" The calendar notes: {noted}." if (noted := self.printed(day)) else ""
        if known["follows"]:
            return f"{said}. It follows {known['follows']}'s timetable.{notes}"
        if timetable and day.weekday() < 5:
            return f"{said}. It follows the regular {day:%A} timetable.{notes}"
        if timetable:
            return f"{said}, but the calendar doesn't say which day's timetable it follows.{notes}"
        return f"{said}.{notes}"

    def _why_no_classes(self, day: date, group: str) -> str:
        held = self.class_days(group)
        before, after = [one for one in held if one < day], [one for one in held if one > day]
        parts = [f"their last class day is {say_date(before[-1])}"] if before else []
        exams = [event for event in self.events if event.kind == "end" and group in event.groups]
        exams = [
            event for event in exams if (not before or event.day > before[-1]) and (not after or event.day < after[0])
        ]
        if exams:
            parts.append(f"their end semester exams start on {say_date(exams[0].day)}")
        if after:
            parts.append(f"their next classes are on {say_date(after[0])}")
        said = listed(parts) if parts else ""
        return f"{said[0].upper()}{said[1:]}." if said else ""


def why_off(day: dict[str, Any]) -> str:
    """ "Holiday - Christmas" and "Janmashtami - Holiday" are both named after the day."""
    return re.sub(r"\s*-?\s*holiday\s*-?\s*", "", day["status"], flags=re.IGNORECASE).strip(" -")


def group_of(batch_year: int | None, today: date) -> str | None:
    """The year of study of a B.Tech batch, as the calendar counts it."""
    if batch_year is None:
        return None
    year = (today.year if today.month >= 6 else today.year - 1) - batch_year + 1
    return str(year) if 1 <= year <= 4 else None


def month_number(name: str) -> int:
    return next(number for number, full in enumerate(MONTHS, 1) if full.startswith(name[:3]))
