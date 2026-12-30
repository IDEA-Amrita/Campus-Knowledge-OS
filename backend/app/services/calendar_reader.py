"""Answers questions about the academic calendar from its stored days, without a language model.

Every word of a message has to be a date, a name the calendar prints or a plain word of such a question. A message with
any other word is left to the other lookups, so that nothing is answered by accident.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher

from app.processing.campus.calendar import OTHER_FIRST_YEARS, say_date
from app.processing.common.text_dates import MONTH, find_dates
from app.services.calendar_days import (
    BREAK,
    CALLED,
    CELEBRATION,
    GROUPS,
    KINDS,
    MONTHS,
    Calendar,
    Event,
    month_number,
    why_off,
)
from app.services.lookup_service import DAYS, Found, listed
from app.services.programmes import year_of_study

NUMBER = r"(\d{1,2})(?:st|nd|rd|th)?"
DATED = re.compile(rf"\b{NUMBER} (?:of )?{MONTH}\b(?! \d{{1,2}}\b)|\b{MONTH} (?:the )?{NUMBER}\b(?!:)")
WHOLE_DATE = re.compile(
    rf"(?:{DATED.pattern})(?:,? 20\d\d\b)?|\b\d{{1,2}}[/.-]\d{{1,2}}[/.-](?:20)?\d\d\b|\b20\d\d-\d\d-\d\d\b"
)
_SHORT_DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})\b")
_RELATIVE = re.compile(r"\bday (?:after tomorrow|before yesterday)\b|\b(?:tomorrow|yesterday|today|tonight)\b")
_WEEKDAY = re.compile(
    r"\b(?:(this|next|coming|upcoming|last) )?(sun|mon|tues?|wed(?:nes)?|thurs?|fri|satu?r?)(?:day)?\b(?! week)"
)
_NTH_SATURDAY = re.compile(
    r"\b(1st|2nd|3rd|4th|5th|first|second|third|fourth|fifth|last) saturday"
    rf"(?: (?:of|in) (?:(?:the )?(this|next) month|{MONTH}))?"
)
# Well-known days that always fall on one date, for when the calendar does not name them.
_FIXED_DAYS = tuple(
    (re.compile(rf"\b(?:{asked})(?! \d)\b"), day)
    for asked, day in (
        (r"new ?year(?:'?s)? eve", "31 december"),
        (r"christmas eve", "24 december"),
        (r"(?:may|labou?r|workers'?) day", "1 may"),
        (r"women'?s'? day", "8 march"),
        (r"teacher'?s'? day", "5 september"),
        (r"children'?s'? day", "14 november"),
        (r"engineer'?s'? day", "15 september"),
        (r"valentine'?s?(?: day)?", "14 february"),
        (r"ambedkar jayan\w+", "14 april"),
    )
)

_EXAM_WORDS = r"(?: (?:exam(?:ination)?s?|test|dates?|schedule|timetable))*"
_THE = r"(?:(?:the|this|our|my|next|odd|even|new) )*"
_VERBS = r"(?: (?:is|are|will|going|to|be|get|getting|did))*"
_ASKED_EVENTS = (
    (
        "last",
        re.compile(
            r"\blast (?:instruction(?:al)?|working|class|teaching) days?\b"
            rf"|\blast day (?:of|for) {_THE}(?:class(?:es)?|college|sem(?:ester)?)\b"
            rf"|\b(?:sem(?:ester)?|class(?:es)?){_VERBS} (?:ends?|ending|over|finish\w*|complet\w*|clos\w*)\b"
            rf"|\bend of {_THE}(?:sem(?:ester)?|class(?:es)?)\b"
        ),
    ),
    ("mid", re.compile(rf"\bmid[\s-]*(?:terms?|sem(?:ester)?s?)\b{_EXAM_WORDS}|\bmids\b{_EXAM_WORDS}")),
    ("end", re.compile(rf"\bend[\s-]*sem(?:ester)?s?\b{_EXAM_WORDS}|\b(?:final|semester) exam(?:ination)?s?\b")),
    (
        "start",
        re.compile(
            rf"\b(?:sem(?:ester)?(?: \d)?|class(?:es)?|college){_VERBS}"
            r" (?:starts?|started|starting|begins?|began|beginning|commenc\w*)\b(?! (?:again|back))"
            rf"|\b(?:start|starting|beginning|commencement)(?: date)? (?:of|for) {_THE}"
            r"(?:sem(?:ester)?(?: \d)?|class(?:es)?|college)\b"
        ),
    ),
)
_UNTIL = re.compile(
    r"\bhow (?:many|much)(?: more)? (?:days?|weeks?|months?|time)\b"
    r"(?=.*\b(?:left|until|till|to|for|before|away|more|is)\b)"
    r"|\b(?:days?|weeks?|time) (?:left|remaining|more|to go|until|till)\b|\bhow (?:long|far|soon)\b|\bcountdown\b"
)
_CLASS_DAYS = re.compile(r"\b(?:working|class|instruction(?:al)?|college) days?\b")
_WORKING = r"(?:working|class|instruction(?:al)?|college) days?"
_COUNT = re.compile(r"\bhow many\b|\b(?:no\.?|number) of\b|\bcount\b|\btotal\b")
_REOPEN = re.compile(
    r"\bre-?open\w*\b|\bresum\w*\b|\brestart\w*\b|\b(?:starts?|begins?|opens?) (?:again|back)\b"
    r"|\bback to (?:college|class(?:es)?|campus)\b|\bcome back\b|\breturn\b"
)
# "Which day's timetable", "what day order", "whose timetable" and "which timetable do we follow".
_WHICH_TIMETABLE = re.compile(
    r"\b(?:which|what|whose)(?: is)?(?: the)? (?:week ?)?day(?:'?s)? (?:time ?table|schedule|order|class(?:es)?)\b"
    r"|\bday order\b|\bfollow(?:s|ed|ing)?\b|\b(?:whose|which|what) (?:time ?table|schedule)\b"
    r"|\btime ?table (?:of |is )?(?:which|what|whose)(?: day)?\b"
)
_TIMETABLE = re.compile(rf"{_WHICH_TIMETABLE.pattern}|\btime ?table\b|\bday(?:'?s)? order\b")
_WHICH_DAY = re.compile(
    r"\b(?:what|which) (?:is )?(?:the )?(?:week ?)?(?:day|date)\b|\b(?:day|date) (?:is |of )?(?:it |today|tomorrow)"
    r"|\b(?:today|tomorrow) (?:day|date)\b|^what is today$|^today$|\bwhy\b"
)
_OFF = re.compile(r"\bholidays?\b|\bleaves?\b|\boff\b|\bno class(?:es)?\b|\bvacations?\b|\bbreaks?\b|\bclosed\b")
_WINTER = re.compile(
    r"\b(?:winter|sem(?:ester)?|mid[\s-]?year)(?:'s)? (?:breaks?|vacations?|vacay|holidays?|leaves?|off)\b"
)
# "Till when is the winter break" and "is it over": the day that matters is its last one.
_ENDING = r"ends?|ending|ended|over|finish\w*|complet\w*|till|until|up ?to|last (?:day|date)"
_STARTING = r"starts?|starting|begins?|beginning|commenc\w*|first (?:day|date)|from when|since when"
_SUMMER = re.compile(r"\bsummer (?:breaks?|vacations?|holidays?|leave)\b")
_OVERVIEW = re.compile(r"\b(?:academic )?calendar\b|\b(?:important|key|main) (?:dates?|days?)\b")
_SPECIAL = re.compile(r"\b(?:special|occasions?|functions?|celebrated|happening|happens|going on)\b")
_CLOCK_ASKED = re.compile(
    r"\bwhat(?: is)?(?: the)? (?:current )?time(?: is it)?(?: (?:right )?now)?$|^(?:current )?time(?: now)?$"
)
_LONG_WEEKEND = re.compile(r"\blong weekends?\b")
_DAYS_OFF = re.compile(
    r"\bhow many (?:days?'? (?:off|(?:of )?(?:leaves?|holidays?|breaks?|vacation)|(?:is|are) (?:the |there )?.*"
    r"(?:holidays?|leaves?|off|breaks?|vacation))|holidays?|leaves?)\b"
    r"|\bhow long (?:is|are|does|will|do) .*\b(?:holidays?|leaves?|breaks?|vacations?|off)\b"
)
_SPAN = re.compile(
    r"\b(?:(?:in|for|during|of|on|within) )?(?:the )?(?P<which>this|next|coming|last|current|whole|entire"
    r"|rest of (?:the|this)) (?:academic )?(?P<unit>week|month|sem(?:ester)?|year)\b"
)
_IN_MONTH = re.compile(rf"\b(?:in|of|for|during|this|next)(?: the)?(?: month(?: of)?)? {MONTH}(?: (20\d\d))?\b")
_BARE_MONTH = re.compile(
    r"\b(january|jan|february|feb|march|april|june|july|august|september|october|november|december|dec|nov|oct|sept?"
    r"|aug)(?: month)?(?: (20\d\d))?\b|\b(may) month(?: (20\d\d))?\b"
)
_HELD = r"(?:class(?:es)?|college|working)"
_HELD_ASKED = re.compile(
    rf"^(?:(?:so|and|ok|then|but) )?(?:is|are|do|does|will|did|was|were|have|any|if|whether|can|should)\b.*\b{_HELD}\b"
    rf"|\b{_HELD}\b.*\b(?:or not|there|undo|irukka|aano)\b|\bcollege\b|^{_HELD}(?: \w+){{1,2}}$"
)
_FILLER = set(
    """a about aano ah all also am amrita an and any anything are as ase at attend back be been between bro btech by can
    cb check class classes clg coimbatore college come comes coming conducted confirm could current currently da date
    dates day days dear did do does doing dude due during each end ended ending ends engineering every exact exactly
    exam examination examinations exams finish finished finishes for friend from full get gets getting give go going
    gonna got guys had happen has have having held hello hey hi how i if in irukka is it it's its just know left let
    like list ma mam marked may me month my need no normal not now of official officially ok okay on one ones only open
    or order our out planned please possible present really regular regularly remaining say schedule see sem semester
    shall should show sir so start starts starting student students still sure tell than that the their them then there
    these they thing this those till timing to ug under undo until university upcoming upto us usual usually want was we
    week well were what when whether which while who whole why will with within working would year yes you your
    according per away announced campus next actually suppose supposed over long""".split()
)
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": 9}


class _Words:
    """What is left of a message while its parts are recognised."""

    def __init__(self, text: str) -> None:
        self.text = text

    def put(self, text: str) -> None:
        self.text = " ".join(text.split())

    def take(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        found = pattern.search(self.text)
        if found:
            self.put(f"{self.text[: found.start()]} , {self.text[found.end() :]}")
        return found

    def take_all(self, pattern: re.Pattern[str]) -> bool:
        found = pattern.search(self.text) is not None
        self.put(pattern.sub(" , ", self.text))
        return found

    def unknown(self) -> list[str]:
        return [word for word in re.findall(r"[a-z0-9][a-z0-9']*", self.text) if word not in _FILLER]


@dataclass
class _Asked:
    text: str
    today: date
    group: str | None = None  # The year of study the answer is for.
    group_named: bool = False
    semester: int | None = None
    day: date | None = None
    weekday: bool = False  # The day was named as "friday".
    impossible: str | None = None  # "29 february 2027"
    older: bool = False  # The date is only in the calendar as one of the year before.
    names: list[date] = field(default_factory=list)
    span: tuple[date, date] | None = None
    span_name: str = "the rest of this semester"
    season: str | None = None  # "odd" or "even"
    cues: set[str] = field(default_factory=set)

    def says(self, pattern: str) -> bool:
        return re.search(rf"\b(?:{pattern})\b", self.text) is not None


# ---------------------------------------------------------------------------------------------------------------------
# Dates


def _safe(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _coming(month: int, number: int, today: date) -> date | None:
    """A date without its year. One long past means the one still to come."""
    for year in (today.year, today.year + 1):
        day = _safe(year, month, number)
        if day and day >= today - timedelta(60):
            return day
    return None


def _month_span(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year + month // 12, month % 12 + 1, 1) - timedelta(1)


def _nth_saturday(found: re.Match[str], today: date) -> date | None:
    number = _ORDINALS.get(found[1]) or int(found[1][0])
    months = [(today.year + (today.month + n - 1) // 12, (today.month + n - 1) % 12 + 1) for n in range(12)]
    if found[3]:
        months = [one for one in months if one[1] == month_number(found[3])]
    elif found[2]:
        months = months[:1] if found[2] == "this" else months[1:2]
    for year, month in months:
        inside = [day for n in range(1, 32) if (day := _safe(year, month, n)) and day.weekday() == 5]
        day = inside[-1] if number == 9 else inside[number - 1] if number <= len(inside) else None
        # The one of this month, or of the next when it is over.
        if day and (day >= today or found[2] or found[3]):
            return day
    return None


def day_named(message: str, today: date) -> date | None:
    """The one date a message names: today, tomorrow or "26 dec"."""
    text = message.lower()
    tomorrow = r"(?:tomorrow|tomorow|tmrw|tmr|tmw)"
    for pattern, days in (
        (rf"day after {tomorrow}", 2),
        (tomorrow, 1),
        ("day before yesterday", -2),
        ("yesterday", -1),
    ):
        if re.search(rf"\b{pattern}\b", text):
            return today + timedelta(days)
    whole: list[date] = find_dates(text)
    if whole:
        return whole[0]  # A year that was typed counts.
    for found in DATED.finditer(text):
        if day := _coming(month_number(found[2] or found[3]), int(found[1] or found[4]), today):
            return day
    if re.search(r"\b(?:today|now)\b", text):
        return today
    saturday = _NTH_SATURDAY.search(text)
    return _nth_saturday(saturday, today) if saturday else None


def weekday_named(text: str, today: date) -> date | None:
    """The coming day that "friday" or "this sunday" means. "On sundays" means none."""
    found = _WEEKDAY.search(text)
    if found is None or found[1] == "last":
        return None
    number = next(place for place, name in enumerate(DAYS) if name.lower().startswith(found[2][:3]))
    ahead = (number - (today.weekday() + 1)) % 7
    return today + timedelta(ahead or (0 if found[1] in (None, "this") else 7))


def _read_day(words: _Words, calendar: Calendar, asked: _Asked) -> None:
    today = asked.today
    if found := words.take(_RELATIVE):
        asked.day = day_named(found[0].replace("tonight", "today"), today)
        words.take_all(_RELATIVE)
    elif found := words.take(WHOLE_DATE):
        written = re.sub(r"(?<=[/.-])(\d\d)$", r"20\1", found[0])
        asked.day = day_named(written, today)
        if asked.day is None:
            asked.impossible = found[0]
        elif asked.day not in calendar.days and not re.search(r"20\d\d", written):
            before = _safe(asked.day.year - 1, asked.day.month, asked.day.day)
            if before in calendar.days:
                asked.day, asked.older = before, True
    elif found := words.take(_SHORT_DATE):
        asked.day = _coming(int(found[2]), int(found[1]), today) if int(found[2]) <= 12 else None
        asked.impossible = None if asked.day else found[0]
    elif found := words.take(_NTH_SATURDAY):
        asked.day = _nth_saturday(found, today)
    if asked.day:
        words.take(_WEEKDAY)  # "Saturday jan 9" names one day.


def _read_weekday(words: _Words, asked: _Asked) -> None:
    found = words.take(_WEEKDAY)
    if not found or asked.day:
        return
    number = next(place for place, name in enumerate(DAYS) if name.lower().startswith(found[2][:3]))
    ahead = (number - (asked.today.weekday() + 1)) % 7
    ahead = ahead - 7 if found[1] == "last" else ahead or (0 if found[1] == "this" else 7)
    asked.day, asked.weekday = asked.today + timedelta(ahead), True


def _read_span(words: _Words, calendar: Calendar, asked: _Asked) -> None:
    today = asked.today
    if found := words.take(_SPAN):
        which, unit = found["which"], found["unit"][:3]
        step = 1 if which in ("next", "coming") else -1 if which == "last" else 0
        if unit == "wee":
            start = today + timedelta(7 * step - today.weekday())
            name = {1: "next week", 0: "this week", -1: "last week"}[step]
            asked.span, asked.span_name = (start, start + timedelta(6)), name
        elif unit == "mon":
            year, month = today.year + (today.month + step - 1) // 12, (today.month + step - 1) % 12 + 1
            asked.span, asked.span_name = _month_span(year, month), f"{MONTHS[month - 1].capitalize()} {year}"
        elif step == 0:
            held = calendar.class_days(asked.group, today) or [calendar.last]
            asked.span = (today, held[-1] if unit == "sem" else calendar.last)
            asked.span_name = "the rest of this semester" if unit == "sem" else "the rest of this academic year"
        else:
            words.put(f"{words.text} {found[0]}")  # Another semester or year is not in this calendar.
            asked.cues.add("elsewhere")
        return
    found = words.take(_IN_MONTH) or words.take(_BARE_MONTH)
    if found:
        named, year_named = (found[1], found[2]) if found[1] else (found[3], found[4])
        month = month_number(named)
        year = int(year_named) if year_named else today.year + (1 if month < today.month - 1 else 0)
        asked.span, asked.span_name = _month_span(year, month), f"{MONTHS[month - 1].capitalize()} {year}"
    elif not asked.day and (whole := words.take(re.compile(r"\b(?:(?:in|of|for) )?(20\d\d)\b"))):
        asked.span, asked.span_name = (date(int(whole[1]), 1, 1), date(int(whole[1]), 12, 31)), whole[1]


def _read_names(words: _Words, calendar: Calendar, asked: _Asked) -> None:
    """The days whose printed name is in the message. A small slip in the spelling is allowed."""
    text = words.text
    for pattern, name in CALLED:
        text = pattern.sub(f" {name} ", text)
    known = {name for names in calendar.names.values() for name in names}
    said = set[str]()
    for word in re.findall(r"[a-z]{4,}", text):
        if near := word if word in known else _nearest(word, known):
            said.add(near)
            text = re.sub(rf"\b{word}\b", " , ", text)
    if not said:
        return
    words.put(text)
    celebrated = words.take_all(CELEBRATION)
    fitting: dict[date, tuple[bool, int, bool]] = {}
    for day, names in calendar.names.items():
        if names & said:
            # "Diwali" is the day itself and not its eve, and "new year" is not the Tamil one.
            eve = "eve" in calendar.days[day]["status"].lower() and "eve" not in text
            fitting[day] = (calendar.days[day]["holiday"] == celebrated, len(names ^ said) + eve, day < asked.today)
    best = min(fitting.values())
    asked.names = sorted(day for day, fit in fitting.items() if fit == best)


def _nearest(word: str, known: set[str]) -> str | None:
    if len(word) < 5 or word in _FILLER or word.startswith(("celeb", "holi", "week")):
        return None
    close = [(SequenceMatcher(None, word, name).ratio(), name) for name in known if abs(len(name) - len(word)) <= 3]
    best = max(close, default=(0.0, ""))
    return best[1] if best[0] >= 0.84 else None


# "First year mid term date and second year mid term date" are two questions.
_TWO_YEARS = re.compile(
    r"\b(?P<one>1st|2nd|3rd|4th|first|second|third|fourth|final)(?: years?)?\b(?=.*?\b(?!(?P=one))"
    r"(?:1st|2nd|3rd|4th|first|second|third|fourth|final) years?\b)(?=(?: years?| and| or| &|,))"
)


def _read_group(words: _Words, asked: _Asked) -> None:
    """ "Second years", "sem 4" or "first year mtech"."""
    text = re.sub(r"\bfreshers?\b", "first year", re.sub(r"\b(year)s\b", r"\1", words.text))
    other = re.search(r"\b(?:m\.?tech|m\.?sc|b\.?sc|int(?:egrated)?|pg)\b", text)
    semester = re.search(r"\bsem(?:ester)? ?([1-8])\b|\b([1-8])(?:st|nd|rd|th)? sem(?:ester)?\b|\bs([1-8])\b", text)
    if semester:
        asked.semester = int(semester[1] or semester[2] or semester[3])
        text = text.replace(semester[0], " semester ")
    year = (asked.semester + 1) // 2 if asked.semester else year_of_study(re.sub(r"\bsem\w*", " ", text))
    if year:
        text = re.sub(r"\b(?:[1-5]\s?(?:st|nd|rd|th)|first|second|third|fourth|final|fifth)[\s-]+years?\b", " , ", text)
    if other:
        text = re.sub(rf"\b{re.escape(other[0])}\b", " , ", text)
    words.put(text)
    if year or other:
        asked.group_named = True
        asked.group = OTHER_FIRST_YEARS if other and year in (None, 1) else str(min(year or 1, 4))


# ---------------------------------------------------------------------------------------------------------------------
# Understanding


def answer(calendar: Calendar, message: str, now: datetime, group: str | None) -> Found | None:
    """The answer from the records, or None when the message asks something else as well."""
    text = re.sub(r"[?!,;:()\"]+(?!\d)", " ", message.lower().replace("\u2019", "'"))
    text = " ".join(text.split()).strip(" .")
    if not text or len(text.split()) > 20 or _TWO_YEARS.search(text):
        return None
    asked = _Asked(text, now.date(), group)
    if _CLOCK_ASKED.search(text) and not _Words(_CLOCK_ASKED.sub(" ", text)).unknown() and asked.today in calendar.days:
        said = f"It is {now:%H:%M} in India. Today is {say_date(asked.today)}. {{{asked.today}}}"
        return _found(calendar, [asked.today], said, computed=True)
    kind = _read(calendar, asked)
    if kind is None:
        return None
    if asked.impossible:
        return _no_such_day(asked)
    return _reply(calendar, asked, kind)


def _read(calendar: Calendar, asked: _Asked) -> str | None:
    """Fills in what is asked. Returns the kind of exam or date, "" for none, or None for an unknown word."""
    words, cues = _Words(asked.text), asked.cues
    for pattern, fixed in _FIXED_DAYS:
        words.put(pattern.sub(fixed, words.text, count=1))
    for name, pattern in (("summer", _SUMMER), ("winter", _WINTER)):
        if words.take_all(pattern):
            cues.add(name)
            words.take_all(re.compile(r"\b(?:last|first) (?:day|date)s?(?: of)?\b"))
    _read_group(words, asked)
    _read_names(words, calendar, asked)
    kind = next((kind for kind, pattern in _ASKED_EVENTS if words.take(pattern)), "")
    if kind in ("mid", "end"):
        words.take(_ASKED_EVENTS[0][1])
    _read_day(words, calendar, asked)
    for name, pattern in (
        ("timetable", _TIMETABLE),
        ("until", _UNTIL),
        ("weekend", _LONG_WEEKEND),
        ("overview", _OVERVIEW),
        ("special", _SPECIAL),
        ("reopen", _REOPEN),
        ("class days", _CLASS_DAYS),
        ("count", _COUNT),
    ):
        if words.take_all(pattern):
            cues.add(name)
    _read_span(words, calendar, asked)
    if _wants_saturdays(asked):
        cues.add("saturdays")
        words.put(re.sub(r"\b(?:working )?saturdays?\b", " , ", words.text))
    else:
        _read_weekday(words, asked)
    if words.take_all(_OFF):
        cues.add("off")
    if found := words.take(re.compile(r"\b(after|before|even|odd)\b")):
        cues.add(found[1])
        asked.season = found[1] if found[1] in ("even", "odd") else None
    return None if words.unknown() else kind


def _wants_saturdays(asked: _Asked) -> bool:
    """ "Which saturdays are working", and not "is this saturday working"."""
    if not asked.says("saturdays?") or asked.day:
        return False
    if asked.says("when|which saturdays?|list|all|every|saturdays|next working"):
        return True
    one = asked.says("(?:this|next|coming|upcoming) saturday")
    return not one and bool("count" in asked.cues or asked.span or asked.says("working saturday"))


def _reply(calendar: Calendar, asked: _Asked, kind: str) -> Found | None:
    cues = asked.cues
    if "summer" in cues:
        return _summer(calendar, asked)
    if asked.says(_WORKING) and (cues & {"count", "before"} or asked.says("left|remaining|till|until")):
        if kind or asked.names or "winter" in cues:
            cues.add("until")  # "How many working days are left before the mid sem".
    if kind == "start" and ("winter" in cues or asked.names):
        # "When do classes start after the winter break".
        cues.add("reopen")
        kind = ""
    if kind and (asked.day is None or asked.weekday):
        if asked.says("time") or (asked.day and kind in ("last", "start")):
            return None  # "What time do classes end on monday" is about one day.
        return ("until" in cues and _until_event(calendar, asked, kind)) or _event(calendar, asked, kind)
    if "elsewhere" in cues:
        return None
    turned = bool(cues & {"reopen", "after"})
    if "winter" in cues or ("off" in cues and asked.says("break") and not asked.names):
        return _break(calendar, asked, turned)
    if asked.names:
        return _named(calendar, asked, turned)
    if "saturdays" in cues:
        return _saturdays(calendar, asked)
    if asked.day:
        about = cues & {"off", "class days", "until", "reopen", "after", "special"}
        if not about and not _WHICH_TIMETABLE.search(asked.text) and not _WHICH_DAY.search(asked.text):
            if not _asks_if_held(asked.text):
                return None  # "Monday classes" and "what do I have tomorrow" are about the class timetable.
        return _one_day(calendar, asked, turned)
    if "weekend" in cues:
        return _long_weekend(calendar, asked.today)
    if "class days" in cues and (cues & {"count", "until"} or asked.span):
        return _class_days(calendar, asked)
    if "off" in cues and "reopen" in cues and (back := _break(calendar, asked, True)):
        return back  # "When do classes resume after the holidays".
    if "off" in cues:
        if not asked.span and asked.says("when|till|until") and asked.says(_ENDING):
            return _break(calendar, asked, False) or _holidays(calendar, asked)  # "When do the holidays end".
        return _holidays(calendar, asked)
    if "reopen" in cues or ("class days" in cues and asked.says("next")):
        return _next_class(calendar, asked.today, asked)
    if "overview" in cues or ("special" in cues and asked.span):
        return _overview(calendar, asked)
    return None


def _asks_if_held(text: str) -> bool:
    """ "Is there class on 7 jan", and not "what classes are there on 7 jan" or "is my first class at 9"."""
    if re.search(r"\b(?:what|which|when|where|who|my|our|show|list|timings?|time|first|last|next class)\b", text):
        return False
    return _HELD_ASKED.search(text) is not None


# ---------------------------------------------------------------------------------------------------------------------
# Answers. "{2027-01-09}" in a sentence becomes the number of the source that prints that day.


def _found(calendar: Calendar, days: Iterable[date], said: str, computed: bool = False) -> Found:
    marked = [date.fromisoformat(day) for day in re.findall(r"\{(\d{4}-\d\d-\d\d)\}", said)]
    named = [datetime.strptime(day, "%d %B %Y").date() for day in re.findall(r"\b\d{1,2} [A-Z][a-z]+ 20\d\d\b", said)]
    shown = list(dict.fromkeys(day for day in [*marked, *days, *named] if day in calendar.days))
    pages = {page: place for place, page in enumerate(dict.fromkeys(calendar.days[d]["page"] for d in shown), 1)}

    def number(mark: re.Match[str]) -> str:
        return f"[{pages[calendar.days[date.fromisoformat(mark[1])]['page']]}]"

    direct = re.sub(r"\{(\d{4}-\d\d-\d\d)\}", number, said)
    return Found(calendar.evidence(shown), direct=direct, settled=True, computed=computed)


def _covers(calendar: Calendar) -> str:
    return f"The academic calendar I have runs from {say_date(calendar.first)} to {say_date(calendar.last)}"


def _past(said: str, day: date, today: date) -> str:
    if day >= today:
        return said
    return re.sub(r" (is|are) ", lambda verb: " was " if verb[1] == "is" else " were ", said, count=1)


def _no_such_day(asked: _Asked) -> Found | None:
    found = DATED.search(asked.impossible or "")
    if found is None:
        return None
    number, month = int(found[1] or found[4]), month_number(found[2] or found[3])
    typed = re.search(r"20\d\d", asked.impossible or "")
    year = int(typed[0]) if typed else asked.today.year + (month < asked.today.month)
    length, name = _month_span(year, month)[1].day, f"{MONTHS[month - 1].capitalize()} {year}"
    if number <= length:
        return None
    return Found(missing=f"There is no {number} {name}. That month has {length} days", final=True)


def _summer(calendar: Calendar, asked: _Asked) -> Found:
    missing = "The academic calendar doesn't print a summer vacation"
    exams = exam_dates(calendar, "end", asked.today, asked.group)
    if exams is None:
        return Found(missing=missing, final=True)
    exams.direct = f"{missing}. {exams.direct}"
    return exams


def dated(calendar: Calendar, phrase: str, today: date, group: str | None) -> tuple[str, date] | None:
    """The day that a few words such as "pongal", "mid sem" or "15 jan" stand for, and what it is called."""
    asked = _Asked(" ".join(phrase.lower().split()), today, group)
    kind = _read(calendar, asked)
    if kind is None or asked.impossible or asked.span:
        return None
    if kind and asked.day is None:
        ahead = [event for event in calendar.events if event.kind == kind and event.day >= today]
        own = [event for event in ahead if asked.group is None or asked.group in event.groups]
        whose = f" of {GROUPS[asked.group]}" if asked.group else ""
        name = "the last class day" if kind == "last" else f"the {KINDS[kind].removeprefix('start of the ')}"
        return (f"{'the start of ' if kind != 'last' else ''}{name}{whose}", own[0].day) if own else None
    if asked.names:
        day = next((day for day in asked.names if day >= today), asked.names[-1])
        return calendar.printed(day), day
    if "winter" in asked.cues:
        days = [day for day, known in sorted(calendar.days.items()) if BREAK.search(known["notes"])]
        return ("the winter break", days[0]) if days else None
    if asked.day in calendar.days and asked.day and not asked.cues:
        near = {0: "today", 1: "tomorrow"}.get((asked.day - today).days)
        return near or f"{asked.day:%A}", asked.day
    return None


def exam_dates(calendar: Calendar, kind: str, today: date, group: str | None) -> Found | None:
    """When the next exams of one kind start, or None when the calendar prints no later date."""
    found = _event(calendar, _Asked("", today, group), kind)
    return found if found and found.direct else None


def _line(event: Event) -> str:
    text = re.sub(r"\bYr\b", "year", re.sub(r"\bALL\b", "All", event.text))
    text = re.sub(r"(?<=\w) (?=AISL\b)", ", ", text)
    return f"- {text}: {say_date(event.day)} {{{event.day}}}"


def _event(calendar: Calendar, asked: _Asked, kind: str) -> Found | None:
    """When exams or a semester start, first for the reader's own year of study."""
    events = [event for event in calendar.events if event.kind == kind and event.groups]
    if kind == "start":
        return _semester_start(calendar, asked, events)
    ahead = [event for event in events if event.day >= asked.today]
    if not ahead or asked.says("was|were|did"):
        ahead = [event for event in events if event.day < asked.today] if asked.says("was|were|did") else []
        ahead = ahead[::-1]
    if not ahead:
        return Found(missing=f"The academic calendar prints no later date for the {KINDS[kind]}", final=True)
    group = asked.group
    own = next((event for event in ahead if group in event.groups), None)
    if own is None or group is None:
        intro = (
            f"The academic calendar gives {'this date' if len(ahead) == 1 else 'these dates'} for the {KINDS[kind]}:"
        )
        if asked.group_named and group:
            intro = f"The academic calendar prints no later date for {GROUPS[group]}. For the others:"
        return _found(calendar, [], "\n".join([intro, "", *map(_line, ahead)]))
    who, over = GROUPS[group], own.day < asked.today
    if kind == "last":
        said = f"The last class day of {who} {'was' if over else 'is'} **{say_date(own.day)}**. {{{own.day}}}"
        exam = next((e for e in calendar.events if e.kind == "end" and group in e.groups and e.day > own.day), None)
        if exam:
            said += f" Their end semester exams start on {say_date(exam.day)}. {{{exam.day}}}"
    else:
        verb = "started" if over else "start"
        said = f"The {KINDS[kind]} of {who} {verb} on **{say_date(own.day)}**. {{{own.day}}}"
        if asked.says(r"over|finish\w*|till when|until when|ends?(?! ?sem)|last date|duration|how long"):
            said += " The calendar doesn't print when they end."
    others = [event for event in ahead if group not in event.groups]
    if others and not asked.group_named and not over:
        said += "\n\nThe other years:\n\n" + "\n".join(map(_line, others))
    return _found(calendar, [], said)


def _semester_start(calendar: Calendar, asked: _Asked, events: list[Event]) -> Found | None:
    group, today = asked.group, asked.today
    own = [event for event in events if group is None or group in event.groups]
    season = asked.season or (("even", "odd")[asked.semester % 2] if asked.semester else None)
    fitting = [event for event in own if season is None or event.even == (season == "even")]
    ahead = [event for event in fitting if event.day >= today]
    started = [event for event in fitting if event.day < today]
    if not own:
        return None
    if not ahead and (asked.says("next|new|coming|upcoming") or (season and asked.says("does|do|will|is"))):
        # The coming odd semester is in the calendar of the next academic year.
        following = str(int(group) + 1) if group and group in "123" and not asked.group_named else group
        before = next((e for e in events if not e.even and (following is None or following in e.groups)), None)
        said = "The start of the next semester isn't in this academic calendar"
        if before is None:
            return Found(missing=said, final=True)
        who = GROUPS.get(following or "", "students")
        said += f". This academic year the odd semester of {who} started on {say_date(before.day)}. {{{before.day}}}"
        return _found(calendar, [], said)
    shown = ahead or (started if group is None else started[-1:])
    if group is None:
        intro = "The academic calendar gives these dates for the start of the semester:"
        return _found(calendar, [], "\n".join([intro, "", *map(_line, shown)]))
    event = shown[0]
    name, verb = "even" if event.even else "odd", "starts" if event.day >= today else "started"
    return _found(
        calendar, [], f"The {name} semester of {GROUPS[group]} {verb} on **{say_date(event.day)}**. {{{event.day}}}"
    )


def _distance(days: int) -> str:
    weeks, rest = divmod(days, 7)
    text = f"{days} day{'s' if days != 1 else ''}"
    if weeks == 0:
        return text
    parts = [f"{weeks} week{'s' if weeks != 1 else ''}", *([f"{rest} day{'s' if rest != 1 else ''}"] if rest else [])]
    return f"{text} ({listed(parts)})"


def _left(calendar: Calendar, target: date, name: str, asked: _Asked) -> Found:
    days, group = (target - asked.today).days, asked.group
    inside, name = name, f"{name[0].upper()}{name[1:]}"
    if days <= 0:
        when = "is today" if days == 0 else f"was {_distance(-days)} ago"
        return _found(calendar, [], f"{name} {when}: {say_date(target)}. {{{target}}}", computed=True)
    held = len(calendar.class_days(group, asked.today + timedelta(1), target - timedelta(1)))
    whose = f" for {GROUPS[group]}" if group and calendar.counts else ""
    if asked.says(_WORKING):
        whose = "" if group and GROUPS[group] in inside else whose
        said = f"**{held} class day{'s' if held != 1 else ''}** are left{whose} before {inside}"
        said = f"{said} on {say_date(target)}. {{{target}}} It is {_distance(days)} away."
        return _found(calendar, [], said.replace("** are left", "** is left") if held == 1 else said, computed=True)
    said = f"{name} is in **{_distance(days)}**, on {say_date(target)}. {{{target}}}"
    said += f" That leaves {held} class day{'s' if held != 1 else ''}{whose} before it."
    return _found(calendar, [], said, computed=True)


def _until_event(calendar: Calendar, asked: _Asked, kind: str) -> Found | None:
    group = asked.group
    ahead = [e for e in calendar.events if e.kind == kind and e.day >= asked.today]
    own = next((event for event in ahead if group is None or group in event.groups), None)
    if own is None:
        return None
    name = "the last class day" if kind == "last" else f"the start of the {KINDS[kind].removeprefix('start of the ')}"
    return _left(calendar, own.day, name + (f" of {GROUPS[group]}" if group else ""), asked)


def _next_class(calendar: Calendar, after: date, asked: _Asked) -> Found | None:
    held = calendar.class_days(asked.group, after + timedelta(1))
    if not held:
        return None
    day, before = held[0], held[0] - timedelta(1)
    follows = f" That day follows {name}'s timetable." if (name := calendar.days[day]["follows"]) else ""
    if before not in calendar.days or not calendar.is_off(before):
        said = f"The next day with classes is **{say_date(day)}**. {{{day}}}{follows}"
        pause = [day for day, known in sorted(calendar.days.items()) if BREAK.search(known["notes"])]
        later = calendar.class_days(asked.group, pause[-1]) if pause and pause[0] > day else []
        if later and "reopen" in asked.cues:
            # Nobody asks this about tomorrow.
            said += f" After the winter break, classes start again on **{say_date(later[0])}**. {{{later[0]}}}"
        return _found(calendar, [], said)
    first = calendar.around(before)[0]
    said = f"Classes start again on **{say_date(day)}**. {{{day}}}{follows}"
    said += f" There are none from {say_date(first)} to {say_date(before)}. {{{first}}}" if first != before else ""
    return _found(calendar, [], said)


def _break(calendar: Calendar, asked: _Asked, back: bool) -> Found | None:
    """The winter break is printed as a note on each of its days."""
    days = [day for day, known in sorted(calendar.days.items()) if BREAK.search(known["notes"])]
    if not days:
        return None
    first, last = days[0], days[-1]
    if back:
        return _next_class(calendar, last, asked)
    start, end = calendar.around(first)[0], calendar.around(last)[1]
    waits = asked.says(rf"left|to go|remaining|more|away|before|for the|{_WORKING}|how (?:far|soon)")
    if _DAYS_OFF.search(asked.text) or (not waits and asked.says("how long|how many (?:days|weeks)|duration|length")):
        if not (waits and asked.says("left|to go|remaining|before")):
            said = f"The winter break is **{(last - first).days + 1} days** long, from {say_date(first)} to"
            said += f" {say_date(last)}. {{{first}}} {{{last}}}"
            if start != first or end != last:
                said += f" With the days off beside it, there are no classes for **{(end - start).days + 1} days**,"
                said += f" from {say_date(start)} to {say_date(end)}. {{{start}}} {{{end}}}"
            return _found(calendar, [], said, computed=True)
    if "until" in asked.cues:
        return _left(calendar, first, "the start of the winter break", asked)
    said = f"The winter break is from **{say_date(first)}** to **{say_date(last)}**. {{{first}}}"
    if asked.says(_ENDING) and not asked.says(_STARTING):
        verb = "ended" if last < asked.today else "ends"
        said = f"The winter break {verb} on **{say_date(last)}**. {{{last}}}"
        after = [day for day in sorted(calendar.days) if last < day <= end and why_off(calendar.days[day])]
        if after:
            named = listed([f"{calendar.printed(day)} on {say_date(day)} {{{day}}}" for day in after])
            said += f" The {'day' if len(after) == 1 else 'days'} after it {'is' if len(after) == 1 else 'are'} off as"
            said += f" well: {named}."
        if end + timedelta(1) in calendar.days:
            said += f" So classes start again on **{say_date(end + timedelta(1))}**. {{{end + timedelta(1)}}}"
        return _found(calendar, [], f"{said}\n\nIt starts on {say_date(first)}. {{{first}}}")
    inside = [day for day in sorted(calendar.days) if start <= day <= end and why_off(calendar.days[day])]
    if inside:
        names = [f"{calendar.printed(day)} on {day.day} {day:%B} {{{day}}}" for day in inside]
        said += f" Holidays in and beside it: {listed(names)}."
    if end + timedelta(1) in calendar.days:
        said += f" Classes start again on {say_date(end + timedelta(1))}. {{{end + timedelta(1)}}}"
    return _found(calendar, [last], said)


def _named(calendar: Calendar, asked: _Asked, turned: bool) -> Found | None:
    """ "When is pongal", "is holi a holiday" and "how many days leave for pongal"."""
    days, today = asked.names, asked.today
    first, last, name = days[0], days[-1], calendar.printed(days[0])
    if "before" in asked.cues and not asked.cues & {"until", "count"}:
        held = calendar.class_days(asked.group, None, first - timedelta(1))[-1:]
        said = f"The last day with classes before {name} is **{say_date(held[0])}**. {{{held[0]}}}" if held else ""
        return _found(calendar, [first], said) if held else None
    if turned and asked.says("next (?:holiday|leave)"):
        later = [day for day, known in sorted(calendar.days.items()) if day > last and why_off(known)]
        return _found(calendar, [], f"After {name}: {calendar.say(later[0])} {{{later[0]}}}") if later else None
    if turned:
        return _next_class(calendar, calendar.around(last)[1] if calendar.is_off(last) else last, asked)
    if _DAYS_OFF.search(asked.text):
        asked.cues.add("count")  # "How many days off do we get for pongal".
    waits = "count" not in asked.cues or asked.says(f"left|until|till|to go|remaining|more|away|{_WORKING}")
    if "until" in asked.cues and waits:
        return _left(calendar, first, name, asked)
    if len(days) > 1:
        # A celebration of several days, or a day that comes twice in one academic year.
        if len({calendar.printed(day) for day in days}) == 1 and last - first == timedelta(len(days) - 1):
            verb = "was" if last < today else "is"
            note = "" if calendar.is_off(first) else " The calendar marks these as working days."
            said = f"{name} {verb} from **{say_date(first)}** to **{say_date(last)}**. {{{first}}}{note}"
            return _found(calendar, days, said)
        lines = [f"- {_past(calendar.say(day), day, today)} {{{day}}}" for day in days]
        return _found(calendar, [], "\n".join(["The academic calendar has:", "", *lines]))
    said = f"{_past(calendar.say(first), first, today)} {{{first}}}"
    if not calendar.is_off(first) and asked.says("holiday|leave|off"):
        said = f"No. {said}"
    start, end = calendar.around(first) if calendar.is_off(first) else (first, first)
    if start != end and ("count" in asked.cues or asked.says("holidays|leave|vacations?|break|dates|how long|days")):
        length = (end - start).days + 1
        said += f" There are no classes from {say_date(start)} to {say_date(end)}, {length} days. {{{start}}}"
        return _found(calendar, [end], said, computed=True)
    return _found(calendar, [], said)


def _saturdays(calendar: Calendar, asked: _Asked) -> Found | None:
    """The working Saturdays, or the free ones."""
    today, off = asked.today, "off" in asked.cues
    held = calendar.class_days(asked.group, today)
    start, end = asked.span or (today, held[-1] if held else calendar.last)
    every = [day for day in sorted(calendar.days) if day.weekday() == 5 and start <= day <= end]
    shown = [day for day in every if calendar.is_off(day) == off]
    if asked.says("next|when is") and not asked.span and not asked.says("saturdays"):
        ahead = [day for day in shown if day >= today][:1]
        return _found(calendar, [], f"{calendar.say(ahead[0], True, asked.group)} {{{ahead[0]}}}") if ahead else None
    if not every:
        return None
    name = "Saturdays without classes" if off else "working Saturdays"
    if not shown:
        return _found(calendar, every, f"There are no {name} in {asked.span_name}. {{{every[0]}}}")
    lines = []
    for day in shown:
        follows = calendar.days[day]["follows"]
        about = f"{follows}'s timetable" if follows else calendar.printed(day)
        lines.append(f"- {say_date(day)}{f': {about}' if about else ''} {{{day}}}")
    name = name if len(shown) > 1 else name.replace("Saturdays", "Saturday")
    return _found(calendar, [], "\n".join([f"{len(shown)} {name} in {asked.span_name}:", "", *lines]), computed=True)


def _one_day(calendar: Calendar, asked: _Asked, turned: bool) -> Found | None:
    day, today = asked.day, asked.today
    if day is None:
        return None
    if day not in calendar.days:
        if calendar.first <= day <= calendar.last:
            return None
        return Found(missing=f"{_covers(calendar)}, so it doesn't include {say_date(day)}", final=True)
    if "until" in asked.cues:
        return _left(calendar, day, f"{day.day} {day:%B}", asked)
    if turned:
        return _next_class(calendar, day, asked)
    said = _past(calendar.say(day, "off" not in asked.cues or "timetable" in asked.cues, asked.group), day, today)
    if lead := {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get((day - today).days):
        said = said.replace(say_date(day), f"{lead}, {say_date(day)},", 1)
    if asked.weekday and day.weekday() == 5 and calendar.is_off(day) and day >= today:
        held = [one for one in calendar.class_days(asked.group, day) if one.weekday() == 5][:1]
        if held:
            about = calendar.say(held[0], True).removeprefix(f"{say_date(held[0])} is a working day")
            said += f" {{{day}}} The next working Saturday is {_short(held[0])}{about}"
            day = held[0]
    later = f" The calendar for {day:%B} {day.year + 1} isn't out yet." if asked.older else ""
    found = _found(calendar, [], f"{said} {{{day}}}{later}", computed=asked.older)
    found.day = day if _asks_if_held(asked.text) and not calendar.is_off(day) else None
    return found


def _long_weekend(calendar: Calendar, today: date) -> Found | None:
    for day in sorted(calendar.days):
        if day <= today or not calendar.is_off(day) or calendar.around(day)[0] != day:
            continue
        last = calendar.around(day)[1]
        if (last - day).days < 2:
            continue
        inside = [one for one in sorted(calendar.days) if day <= one <= last and why_off(calendar.days[one])]
        why = f" It includes {listed([calendar.printed(one) for one in inside])}." if inside else ""
        length = f"{(last - day).days + 1} days without classes"
        said = f"The next one is from **{say_date(day)}** to **{say_date(last)}**: {length}.{why} {{{day}}}"
        return _found(calendar, [last, *inside], said, computed=True)
    return None


def _short(day: date) -> str:
    return f"{day.day} {day:%B}"


def _class_days(calendar: Calendar, asked: _Asked) -> Found | None:
    """ "How many working days in january", as the calendar counts them for the reader's year of study."""
    group, today = asked.group, asked.today
    every = calendar.class_days(group, today)
    start, end = asked.span or (today, every[-1] if every else calendar.last)
    held = calendar.class_days(group, max(start, today) if "until" in asked.cues else start, end)
    whose = f" for {GROUPS[group]}" if group and calendar.counts else ""
    inside = [day for day in sorted(calendar.days) if start <= day <= end]
    if not inside:
        return None
    if not held:
        return _found(
            calendar, [], f"There are no class days in {asked.span_name}{whose}. {{{inside[0]}}}", computed=True
        )
    runs: list[list[date]] = []
    for day in held:
        if runs and day - runs[-1][1] == timedelta(1):
            runs[-1][1] = day
        else:
            runs.append([day, day])
    said = f"**{len(held)} class days** in {asked.span_name}{whose}"
    if len(runs) <= 8:
        said += f": {listed([_short(a) if a == b else f'{_short(a)} to {_short(b)}' for a, b in runs])}"
    said += f". {{{held[0]}}}"
    follow = [day for day in held if calendar.days[day]["follows"] and day.weekday() == 5]
    if 0 < len(follow) <= 4:
        parts = [f"Saturday {_short(day)} follows {calendar.days[day]['follows']}'s timetable" for day in follow]
        said += f" {listed(parts)}."
    return _found(calendar, held, said, computed=True)


def _holidays(calendar: Calendar, asked: _Asked) -> Found | None:
    """ "Upcoming holidays", "holidays in january" and "next holiday"."""
    start, end = asked.span or (asked.today, calendar.last)
    inside = [day for day in sorted(calendar.days) if start <= day <= end]
    if not inside:
        return Found(missing=_covers(calendar), final=True)
    named = [day for day in inside if why_off(calendar.days[day])]
    if asked.says("next|upcoming|coming") and not asked.span and not asked.says("holidays|leaves|list|all"):
        ahead = [day for day in named if day >= asked.today]
        if not ahead:
            return None
        left = (ahead[0] - asked.today).days
        ahead_by = {0: "today", 1: "tomorrow"}.get(left, f"in {left} days")
        name = f"{calendar.printed(ahead[0])}, {ahead_by}"
        said = f"The next named holiday is **{say_date(ahead[0])}**: {name}. {{{ahead[0]}}}"
        return _found(calendar, [], said)
    breaks = [day for day in inside if BREAK.search(calendar.days[day]["notes"])]
    entries = [(day, f"- {say_date(day)}: {calendar.printed(day)} {{{day}}}") for day in named]
    if breaks:
        text = f"- {say_date(breaks[0])} to {say_date(breaks[-1])}: {calendar.printed(breaks[0])} {{{breaks[0]}}}"
        entries.append((breaks[0], text))
    lines = [line for _, line in sorted(entries)][: None if asked.span else 16]
    if not asked.span:
        intro, more = "These holidays are ahead:", "Sundays and some Saturdays are off as well."
        return _found(calendar, [], "\n".join([intro, "", *lines, "", more])) if lines else None
    free = [day for day in inside if calendar.is_off(day)]
    when = asked.span_name if asked.span_name.endswith("week") else f"in {asked.span_name}"
    if len(inside) <= 31:
        others = [day for day in free if day not in named and day not in breaks]
        sundays = sum(day.weekday() == 6 for day in others)
        also = [f"{sundays} Sunday{'s' if sundays != 1 else ''}"] if sundays else []
        also += [f"{day:%A} {_short(day)}" for day in others if day.weekday() != 6]
        more = f"Also off: {listed(also)}." if also else ""
        more += f" In all, {len(free)} of the {len(inside)} days have no classes." if len(free) > 1 else ""
    else:
        more = "Sundays and some Saturdays are off as well."
    if not lines:
        return _found(calendar, free, f"No named holiday is {when}. {{{inside[0]}}} {more}".strip(), computed=True)
    return _found(calendar, free, "\n".join([f"Holidays {when}:", "", *lines, "", more]).strip(), computed=True)


def _overview(calendar: Calendar, asked: _Asked) -> Found | None:
    """The dates that matter: holidays, breaks, exams, last class days, working Saturdays and celebrations."""
    group, today = asked.group, asked.today
    held = calendar.class_days(group, today)
    start, end = asked.span or (today, (held[-1] if held else calendar.last) + timedelta(45))
    days = [day for day in sorted(calendar.days) if start <= day <= end]
    if not days:
        return Found(missing=_covers(calendar), final=True)
    breaks = [day for day in days if BREAK.search(calendar.days[day]["notes"])]
    others = {event.day for event in calendar.events} - {
        event.day for event in calendar.events if group is None or group in event.groups
    }
    lines = []
    for day in days:
        known, name = calendar.days[day], say_date(day)
        if day in breaks:
            if day == breaks[0]:
                lines.append(f"- {name} to {say_date(breaks[-1])}: {calendar.printed(day)} {{{day}}}")
        elif known["holiday"]:
            lines += [f"- {name}: holiday, {calendar.printed(day)} {{{day}}}"] if why_off(known) else []
        elif known["notes"] and (day not in others or len(days) <= 31):
            parts = [f"{known['follows']}'s timetable" if known["follows"] else "", calendar.printed(day)]
            lines.append(f"- {name}: {'; '.join(filter(None, parts))} {{{day}}}")
    if not lines:
        return _found(
            calendar, [], f"The academic calendar prints nothing special for {asked.span_name}. {{{days[0]}}}"
        )
    whose = f" for {GROUPS[group]}" if group and len(days) > 31 else ""
    intro = f"From the academic calendar, {asked.span_name if asked.span else 'the dates ahead'}{whose}:"
    return _found(calendar, breaks[-1:], "\n".join([intro, "", *lines]), computed=True)
