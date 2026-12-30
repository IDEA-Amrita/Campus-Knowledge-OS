"""Answers from the stored weekly timetables: classes, free periods, staff, and sections side by side."""

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CurriculumCourse, Document, TimetableEntry
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services import advisor_service
from app.services.lookup_service import DAYS, Found, best, current_semester, evidence_from, listed
from app.services.programmes import (
    ALIASES,
    SHORT_CODES,
    course_named_in,
    course_score,
    degree_of,
    match_programme,
    year_of_study,
)
from app.services.rbac import reader_scope

# A class counts as "after 14:00" when at least this much of it is.
MIN_OVERLAP_MINUTES = 20
ALMOST = 5  # Minutes.
MAX_ROWS = 45
INDIA = timezone(timedelta(hours=5, minutes=30))
Window = tuple[time, time]


# What students call a course whose name says something else, by the letters of its code.
_SUBJECTS = (
    (re.compile(r"maths?|mathematics"), "MAT"),
    (re.compile(r"physics|phy"), "PHY"),
    (re.compile(r"chemistry|chem"), "CHY"),
    (re.compile(r"english|communicative english"), "ENG"),
    (re.compile(r"life ?skills?|soft ?skills?|lse|cir(?: class(?:es)?)?"), "LSE"),
    (re.compile(r"values?|amrita values?|(?:mahabharata|ramayana)"), "ADM"),
)


_IS_LAB = re.compile(r" (?:labs?|laborator(?:y|ies)|practicals?)(?: (?:class(?:es)?|sessions?|hours?))?$")


@dataclass
class Week:
    """One section's timetable."""

    degree: str
    code: str
    section: str
    semester: int
    document: Document
    classes: list[TimetableEntry] = field(default_factory=list)
    names: dict[str, str] = field(default_factory=dict)  # Official course names from the curricula.
    edge: str = ""  # Only the "first" or "last" class of each day is left in it.

    @property
    def who(self) -> str:
        return f"{programme_name(self.degree, self.code)} {self.section} (semester {self.semester})"

    @property
    def details(self) -> dict[str, Any]:
        return self.document.metadata_json.get("extraction") or {}

    @property
    def slots(self) -> list[dict[str, Any]]:
        return self.details.get("slots") or []

    def name(self, item: TimetableEntry) -> str:
        title = shown(item.title, item.course_code, self.names.get(item.course_code or ""))
        official = _small_letters(self.names.get(item.course_code or "", ""))
        return f"{title} [{official}]" if official and _letters(official) not in _letters(title) else title

    def matching(self, course: str) -> list[TimetableEntry]:
        plain = " ".join(course.lower().split())
        theory, lab = plain.endswith(" theory"), _IS_LAB.search(plain) is not None
        plain = course = re.sub(r" (?:theory|class(?:es)?)$", "", _IS_LAB.sub("", plain))
        letters = next((letters for names, letters in _SUBJECTS if names.fullmatch(plain)), None)

        def score(item: TimetableEntry) -> float:
            printed = _plain_title(item)
            official = self.names.get(item.course_code or "", "")
            named = max(course_score(course, item.course_code, name) for name in (printed, official))
            return max(named, 0.8 if letters and letters in (item.course_code or "") else 0)

        if lab and (labs := best([item for item in self.classes if item.is_lab], score)):
            return labs
        found = best(self.classes, score)
        return [item for item in found if not item.is_lab] or found if theory else found

    def called(self) -> list[tuple[str, str]]:
        """Every name of its courses, each with the code or title it stands for."""
        return [
            (name, item.course_code or item.title)
            for item in self.classes
            for name in (_plain_title(item), self.names.get(item.course_code or "", ""))
        ]

    def line(self, item: TimetableEntry) -> str:
        text = f"{DAYS[item.weekday]} {span(item)}: {self.name(item)}"
        if item.course_code and item.course_code not in item.title:
            text += f" ({item.course_code})"
        if item.room:
            text += f", room {item.room}"
        elif item.is_lab:
            text += ", lab room not stated"
        if item.faculty:
            text += f", taught by {item.faculty}"
        if item.helpers:
            text += f", with {item.helpers}"
        return text + (" [LAB]" if item.is_lab else "")

    def sources(self, shown: list[TimetableEntry], lines: list[str]) -> list[Any]:
        """The grid, and the page that prints the rooms and staff when that is another one."""
        year = self.classes[0].academic_year
        title = f"{self.degree} {self.code} section {self.section}, semester {self.semester}, regular weekly timetable"
        found = [
            evidence_from(self.document, 1, "Class timetable", "\n".join([f"{title} {year or ''}".strip(), *lines]))
        ]
        for page in sorted({item.details_page for item in shown} - {1}):
            printed = {
                f"{item.course_code} {self.name(item)}: room {item.room or 'not stated'}"
                f"; taught by {item.faculty or 'not stated'}" + (f"; with {item.helpers}" if item.helpers else "")
                for item in shown
                if item.details_page == page
            }
            found.append(evidence_from(self.document, page, "Rooms and staff", "\n".join([title, *sorted(printed)])))
        return found


def programme_name(degree: str, code: str) -> str:
    """ "CSE" is the B.Tech programme, every other degree is named."""
    spoken = {"MTech": "M.Tech", "IMSc": "Int. M.Sc.", "MSC": "M.Sc.", "BSC": "B.Sc.", "MA": "M.A."}
    return code if degree == "BTech" else f"{spoken.get(degree, degree)} {code}"


def settle_year(wanted: Lookup, message: str, today: date) -> Lookup:
    """ "2nd year" is arithmetic, so it isn't left to a language model, which may read it as semester 2."""
    year = year_of_study(message)
    if year is None or wanted.tool not in ("timetable", "exams"):
        return wanted
    started = today.year if today.month >= 6 else today.year - 1
    return wanted.model_copy(update={"batch_year": started - year + 1, "semester": None})


def _days_in(text: str, today: date) -> list[str]:
    """Weekdays the message names, with today and tomorrow worked out."""
    named = re.findall(r"\b(sun|mon|tue|wed|thu|fri|sat)(?:day|s|sday|nesday|r|rs|rsday|urday)?\b", text)
    days = [next(day.lower() for day in DAYS if day.lower().startswith(name)) for name in named]
    now = (today.weekday() + 1) % 7  # Sunday is 0 in the records.
    if re.search(r"\byesterday\b", text):
        days.append(DAYS[(now - (2 if "day before yesterday" in text else 1)) % 7].lower())
    if re.search(r"\b(?:tomorrow|tomorow|tmrw|tmr|tmw)\b", text):
        days.append(DAYS[(now + 1) % 7].lower())
    elif re.search(r"\btoday\b", text):
        days.append(DAYS[now].lower())
    return list(dict.fromkeys(days))


# The grid of the campus has its lunch break from 13:15 to 14:05.
_PARTS = (
    (re.compile(r"(?<!good )\bmornings?\b|\b(?:before|pre) lunch\b|\bforenoon\b"), {"before": "13:15"}),
    (re.compile(r"(?<!good )\bafternoons?\b|\b(?:after|post) lunch\b"), {"after": "13:15"}),
    (re.compile(r"(?<!good )\bevenings?\b"), {"after": "16:00"}),
)
# "Which class has os lab on monday" is about all sections, "which class do I have" is not.
WHICH_CLASS = (
    r"\b(?:which|what) class(?:es)? (?:has|have|is|are) (?!(?:i|we|there|it|on|in|at|now|next|my|our|running|going"
    r"|today|tomorrow|happening|first|last)\b)"
)


_A_CLOCK = r"(\d{1,2}(?:[:.]\d{2})?(?:\s*[ap]\.?m\b)?)(?![\w:])"
# "After 2 hours", "before 5 jan" and "after 3 classes" name no clock.
_LIMITS = re.compile(
    rf"\b(after|before) {_A_CLOCK}(?! ?(?:hours?|hrs?|min\w*|days?|weeks?|months?|class\w*|periods?|slots?|labs?|marks?"
    r"|credits?|years?|sem\w*|jan\w*|feb\w*|mar\w*|apr\w*|may|june?|july?|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)\b)"
)


def settle(wanted: Lookup, message: str, today: date, previous: dict[str, Any] | None = None) -> Lookup:
    """Plain words that leave no doubt. The planning model sometimes misses them."""
    wanted = settle_year(wanted, message, today)
    if wanted.tool != "timetable":
        return wanted
    text, changes = message.lower(), dict[str, Any]()
    if re.match(r"\W*(?:i mean|i meant|sorry|no i)\b", text) and previous and previous.get("tool") == "timetable":
        # A correction keeps what it does not mention.
        kept = {"programme", "semester", "degree", "weekdays"}
        changes |= {key: value for key, value in previous.items() if key in kept and not getattr(wanted, key)}
    if days := _days_in(text, today):
        changes["weekdays"] = days
    if found := re.search(r"\bslot\s*(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th)\s+(?:slot|hour|period)\b", text):
        changes |= {"slot": int(found[1] or found[2]), "after": None, "before": None, "at": None}
    elif found := re.search(rf"\bat {_A_CLOCK}", text):
        changes |= {"at": Lookup.clock(found[1]), "after": None, "before": None}
    elif limits := {found[1]: Lookup.clock(found[2]) for found in _LIMITS.finditer(text)}:
        changes |= {"at": None, "after": None, "before": None, **limits}
    elif not (wanted.slot or wanted.at or wanted.after or wanted.before):
        changes |= next((part for words, part in _PARTS if words.search(text)), {})
    if (
        re.search(r"\b(?:which|what|any|all)(?: \w+)? (?:sec|secs|sections?|sessions?)\b", text)
        or re.search(r"\b(?:which|what) .{0,20}\bsections\b", text)
        or re.search(WHICH_CLASS, text)
    ):
        changes |= {"all_sections": True, "section": None}
    no_class = r"\b(?:no|without|don'?t have|not have) (?:any )?(?:class|classes|hours)\b"
    if re.search(rf"\bfree\b(?! elective)|{no_class}", text):
        changes["free"] = True
    return wanted.model_copy(update=changes)


async def class_of(db: AsyncSession, user: CurrentUser, wanted: Lookup, today: date) -> tuple[list[Week], Found | None]:
    """The timetable a lookup means: one week, or every section's when they are compared. Otherwise what is missing."""
    entry = TimetableEntry
    allowed = select(entry).join(Document, Document.id == entry.document_id).where(reader_scope(user))
    groups = (
        await db.execute(
            allowed.with_only_columns(entry.degree, entry.department_code, entry.section, entry.semester).distinct()
        )
    ).all()
    known = {row.department_code: row.department_code for row in groups}
    asked_programme = wanted.programme or user.department_code
    code = match_programme(asked_programme, known)
    if code is None:
        if asked_programme:
            named = asked_programme.upper() in {*ALIASES, *SHORT_CODES}
            return [], Found(missing=f"No class timetable for {asked_programme} has been added", final=named)
        return [], Found(
            ask="Which class is this for? Tell me the programme, section and semester, such as CSE B semester 4."
        )
    options = [row for row in groups if row.department_code == code]
    degrees = {row.degree for row in options}
    degree = degree_of(wanted.degree)
    degree = next((name for name in degrees if name.lower() == (degree or "BTech").lower()), None)
    if degree:
        options = [row for row in options if row.degree == degree]
    semester = wanted.semester
    # The reader's own semester says nothing about another programme or degree.
    own = (not wanted.programme or code == user.department_code) and degree_of(wanted.degree) in (None, "BTech")
    if semester is None and (batch := wanted.batch_year or (user.batch_year if own else None)):
        semester = current_semester(batch, today)
    section = (wanted.section or "").upper() or None
    mine = (
        user.section and code == user.department_code and user.batch_year
        and semester == current_semester(user.batch_year, today) and not wanted.all_sections
    )  # fmt: skip
    if section is None and mine and any(row.section == user.section for row in options if row.semester == semester):
        section = user.section
    chosen = [row for row in options if semester in (None, row.semester) and section in (None, row.section)]
    if not chosen:
        name = " ".join(filter(None, [code, section, f"semester {semester}" if semester else None]))
        have = sorted({row.semester for row in options if section in (None, row.section)})
        note = f" There are timetables for semester {listed(have, 'and')}." if have else ""
        return [], Found(missing=f"No timetable for {name} has been added.{note}", final=True)
    if wanted.course and len({row.semester for row in chosen}) > 1 and len({row.degree for row in chosen}) == 1:
        # "Who teaches os in cse b" can only mean the semester that has it now.
        query = allowed.where(entry.department_code == code, entry.degree == chosen[0].degree)
        query = query.where(entry.section.in_({row.section for row in chosen}))
        having: set[tuple[str, int]] = set()
        for number in sorted({row.semester for row in chosen}):
            weeks = await _weeks(db, user, query.where(entry.semester == number))
            having |= {(week.section, number) for week in weeks if week.matching(wanted.course)}
        if len({number for _, number in having}) == 1:
            chosen = [row for row in chosen if (row.section, row.semester) in having]
        elif not having and wanted.programme and not wanted.semester:
            nothing = f"No timetable of {code} has {wanted.course} this semester"  # "Who teaches os in mechanical".
            return [], Found(missing=nothing, unsure=True)
    if wanted.all_sections and len({(row.degree, row.semester) for row in chosen}) == 1:
        query = allowed.where(entry.department_code == code, entry.degree == chosen[0].degree)
        query = query.where(entry.semester == chosen[0].semester)
        return [week for week in await _weeks(db, user, query) if week.section in {row.section for row in chosen}], None
    if len(chosen) > 1:
        sections, semesters = sorted({r.section for r in chosen}), sorted({r.semester for r in chosen})
        chosen = sorted(chosen, key=lambda row: (row.semester, row.section))
        parts = []
        if len(sections) > 1:
            parts.append(f"section ({listed(sections, 'or')})")
        if len(semesters) > 1:
            parts.append(f"semester ({listed(semesters, 'or')})")
        if len({row.degree for row in chosen}) > 1:
            parts.append("degree")
        about = code + (f" semester {semesters[0]}" if len(semesters) == 1 else "")
        choices = [f"{row.department_code} {row.section} semester {row.semester}" for row in chosen]
        return [], Found(ask=f"Which {listed(parts)} of {about}?", choices=choices[:8])
    row = chosen[0]
    query = allowed.where(entry.department_code == code, entry.degree == row.degree)
    return await _weeks(db, user, query.where(entry.section == row.section, entry.semester == row.semester)), None


async def timetable(db: AsyncSession, user: CurrentUser, wanted: Lookup, today: date, message: str = "") -> Found:
    weeks, problem = await class_of(db, user, wanted, today)
    if wanted.about == "contact" and not wanted.course and wanted.all_sections:
        if everyone := await _all_advisors(db, user, wanted, weeks, today):
            return everyone
    if wanted.about == "contact" and not wanted.course and not (problem and problem.ask):
        if advisors := await _advisors(db, user, wanted, weeks, today):
            return advisors
    if problem:
        return problem
    text = message.lower()
    if wanted.all_sections:
        now = datetime.now(INDIA)
        this_day = [f"{now:%A}".lower()]
        if _RIGHT_NOW.search(text) and not wanted.at and wanted.weekdays in ([], this_day):
            wanted = wanted.model_copy(update={"weekdays": this_day, "at": f"{now:%H:%M}"})
        group = programme_name(weeks[0].degree, weeks[0].code)
        return _compare(f"{group} semester {weeks[0].semester}", weeks, wanted)
    week = weeks[0]
    if course := wanted.course or course_named_in(message, week.called()):
        wanted = wanted.model_copy(update={"course": course})
    if wanted.about in ("faculty", "contact"):
        return _staff(week, wanted)
    if _NOW.search(text) and not wanted.course and (not wanted.weekdays or _RIGHT_NOW.search(text)):
        return _at_the_moment(week, text, datetime.now(INDIA))
    who, where = _WHO.search(text) is not None, _WHERE.search(text) is not None
    if wanted.free:
        return _free(week, wanted)
    if _COUNTED.search(text) and (wanted.course or wanted.weekdays or wanted.labs_only):
        return _count(week, wanted)
    if nth := NTH_CLASS.search(text):
        week = _only(week, wanted, nth[1])
    elif edge := _EDGE.search(text):
        week = _only(week, wanted, "first" if edge["first"] else "last")
    return _classes(week, wanted, who, where)


async def _advisors(
    db: AsyncSession, user: CurrentUser, wanted: Lookup, weeks: list[Week], today: date
) -> Found | None:
    """The advisors of a class, which some timetables name and the yearly lists always do."""
    started = today.year if today.month >= 6 else today.year - 1
    if weeks:
        week = weeks[0]
        printed = (week.details.get("advisors") or {}).get("names") or []
        batch, pg = started - (week.semester - 1) // 2, week.degree != "BTech"
        return await advisor_service.of_class(db, user, week.code, week.section, batch, pg, printed)
    code = match_programme(wanted.programme, dict.fromkeys(ALIASES, ""), wanted.degree)
    semester = wanted.semester
    year = wanted.batch_year or (started - (semester - 1) // 2 if semester else user.batch_year)
    if code is None or year is None or (degree_of(wanted.degree) == "BTech" and not wanted.section):
        return None
    pg = degree_of(wanted.degree) not in (None, "BTech")
    return await advisor_service.of_class(db, user, code, (wanted.section or "").upper(), year, pg, [])


async def _all_advisors(
    db: AsyncSession, user: CurrentUser, wanted: Lookup, weeks: list[Week], today: date
) -> Found | None:
    """ "Class advisors of all sections" and "class advisors of cse 2024"."""
    started = today.year if today.month >= 6 else today.year - 1
    degree = degree_of(wanted.degree)
    code = match_programme(wanted.programme or user.department_code, dict.fromkeys(ALIASES, ""), wanted.degree)
    if weeks:
        code, year = weeks[0].code, started - (weeks[0].semester - 1) // 2
        degree = weeks[0].degree
    else:
        own = user.batch_year if not wanted.programme or code == user.department_code else None
        year = wanted.batch_year or (started - (wanted.semester - 1) // 2 if wanted.semester else own or 0)
    if code is None:
        return None
    if not year:
        batches = await advisor_service.batches_of(db, user, code)
        if not batches:
            return None
        choices = [f"Class advisors of {code} {batch} batch" for batch in batches]
        return Found(ask=f"The class advisors of which {code} batch: {listed(batches, 'or')}?", choices=choices)
    printed = {
        week.section: (week.document, names)
        for week in weeks
        if (names := (week.details.get("advisors") or {}).get("names") or [])
    }
    return await advisor_service.of_batch(db, user, code, year, degree not in (None, "BTech"), printed)


_WHO = re.compile(r"\bwho\b|\b(?:teachers?|facult(?:y|ies)|professors?|sir|mam|madam|staff)\b")
_WHERE = re.compile(r"\b(?:where|rooms?|classrooms?|venues?|halls?|location)\b")
_COUNTED = re.compile(r"\bhow many\b|\b(?:number|no\.?|count) of\b|\btotal (?:classes|hours|periods|labs)\b")


def _count(week: Week, wanted: Lookup) -> Found:
    """ "How many DAA classes in a week", with the classes it counts."""
    found = _classes(week, wanted)
    if found.unsure or not found.direct:
        return found
    held = week.matching(wanted.course) if wanted.course else week.classes
    held = [item for item in held if not wanted.weekdays or item.weekday in days_of(wanted)]
    window, limits = window_of(wanted, week.slots)
    held = [item for item in held if item.is_lab or not wanted.labs_only]
    held = [item for item in held if during(item.starts_at, item.ends_at, window)]
    if not held:
        return found
    labs = sum(item.is_lab for item in held)
    slots = sum(
        slot["number"] is not None and during(item.starts_at, item.ends_at, _slot_window(slot))
        for item in held
        for slot in week.slots
    )
    name = f"{_plain_title(held[0])} " if wanted.course else ""
    kind = "lab" if wanted.labs_only else "class"
    plural = {"lab": "labs", "class": "classes"}[kind] if len(held) != 1 else kind
    when = f" on {listed([DAYS[day] for day in days_of(wanted)])}" if wanted.weekdays else " a week"
    text = f"{week.who} has **{len(held)} {name}{plural}**{when}{limits}"
    if labs and not wanted.labs_only:
        text += f", {labs} of them {'a lab' if labs == 1 else 'labs'}"
    text += f". Together they take {slots} slots of 50 minutes." if slots and week.slots else "."
    marks = _marks(found.evidence)
    rest = found.direct.split("\n", 1)[1] if "\n" in found.direct else ""
    return replace(found, direct=f"{text} {marks}\n{rest}", computed=True)


def _slot_window(slot: dict[str, Any]) -> Window:
    return time.fromisoformat(slot["starts"]), time.fromisoformat(slot["ends"])


def slots_of_the_day(week: Week, wanted: Lookup, text: str) -> Found:
    """When slots, breaks and the college day start and end, as the class timetables print them."""
    numbered = [slot for slot in week.slots if slot["number"] is not None]
    pauses = [slot for slot in week.slots if slot["pause"]]
    if not numbered:
        return Found(missing=f"The timetable of {week.who} doesn't print its slots", final=True)
    if wanted.slot is not None:
        slot = next((slot for slot in numbered if slot["number"] == wanted.slot), None)
        if slot is None:
            return Found(missing=f"The timetable has no slot {wanted.slot}", final=True)
        lines = [f"Slot {wanted.slot} is from **{slot['starts']} to {slot['ends']}**. [1]"]
        if slot["pause"]:
            lines.append("In this timetable it is the lunch break.")
    elif re.search(r"\b(?:lunch|break|interval|recess)", text):
        said = [
            f"The {'lunch break' if '12:00' <= slot['starts'] <= '14:00' else 'short break'} is from "
            f"**{slot['starts']} to {slot['ends']}**. [1]"
            for slot in pauses
        ]
        if re.search(r"\blunch", text):
            said = [line for line in said if "lunch" in line] or said
        lines = said or ["The timetable prints no fixed break. [1]"]
    elif re.search(r"\b(?:how long|duration|minutes|length)\b", text):
        lines = [f"One slot is 50 minutes, such as {numbered[0]['starts']} to {numbered[0]['ends']}. [1]"]
        lines.append("Most labs take two or three slots.")
    else:
        starts, ends = min(i.starts_at for i in week.classes), max(i.ends_at for i in week.classes)
        lines = [
            f"The slots of the class timetable run from **{numbered[0]['starts']}** to **{numbered[-1]['ends']}**. [1]",
            f"In the week of {week.who}, no class starts before {starts:%H:%M} or ends after {ends:%H:%M}. [1]",
        ]
        rows = [[f"Slot {slot['number']}", f"{slot['starts']} to {slot['ends']}"] for slot in numbered]
        lines.append("\n".join(table(["Slot", "Time"], rows)))
        if pauses:
            lines.append(f"Breaks: {listed([slot['starts'] + ' to ' + slot['ends'] for slot in pauses])}.")
    printed = [f"Slot {slot['number'] or 'break'}: {slot['starts']} to {slot['ends']}" for slot in week.slots]
    evidence = week.sources([], [*lines, *printed, "One slot is 50 minutes."])
    return Found(evidence, direct="\n\n".join(lines), settled=True, computed=True)


# "What class do I have now" and "my next class", but not "next week" or "next semester".
_RIGHT_NOW = re.compile(r"\b(?:right now|now|currently|current (?:class|hour|period|lecture))\b")
_NOW = re.compile(rf"{_RIGHT_NOW.pattern}|\bnext (?:class|hour|period|lecture|lab)\b|\b(?:i|we) have next\b")
_EDGE = re.compile(
    r"\b(?P<first>first (?:class|hour|period|lecture)|(?:class(?:es)?|college) (?:starts?|begins?))\b"
    r"|\blast (?:class|hour|period|lecture)\b|\b(?:class(?:es)?|college) (?:ends?|gets? over|over|finish(?:es)?)\b"
)


_PLACES = {
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "sixth": 6,
    "6th": 6,
    "last but one": -1,
    "second last": -1,
    "second to last": -1,
}
NTH_CLASS = re.compile(rf"\b({'|'.join(sorted(_PLACES, key=len, reverse=True))}) (?=(?:class|lecture)\b)")


def asks_now(message: str) -> bool:
    return bool(_NOW.search(message.lower()))


def _only(week: Week, wanted: Lookup, edge: str) -> Week:
    """The first, the second or the last class of each day. Two halves of a section can have labs at the same time."""
    kept = []
    for day in days_of(wanted) or sorted({item.weekday for item in week.classes}):
        held = [item for item in week.classes if item.weekday == day]
        if place := _PLACES.get(edge):
            starts = sorted({item.starts_at for item in held})
            kept += [item for item in held if item.starts_at in starts[place - 1 : place]]  # -1 is the last but one.
        elif held and edge == "first":
            kept += [item for item in held if item.starts_at == min(one.starts_at for one in held)]
        elif held:
            kept += [item for item in held if item.ends_at == max(one.ends_at for one in held)]
    return replace(week, classes=kept, edge=edge) if kept else week


def _place_and_teacher(item: TimetableEntry) -> str:
    """ ", ABIII - A103, with Dr. A Teacher", as far as the timetable prints them."""
    return "".join([f", {item.room}" if item.room else "", f", with {item.faculty}" if item.faculty else ""])


_AFTER_NEXT = re.compile(r"\bafter (?:the |my |our )?next (?:class|hour|period|lecture|lab)\b")


def _at_the_moment(week: Week, message: str, now: datetime) -> Found:
    """The class that is running and the one after it, by the regular timetable."""
    today, clock = (now.weekday() + 1) % 7, now.time()
    asked = [item for item in week.classes if item.is_lab] if "lab" in message else week.classes
    running = [item for item in asked if item.weekday == today and item.starts_at <= clock < item.ends_at]

    def away(item: TimetableEntry) -> tuple[int, time]:
        return (item.weekday - today) % 7 or (7 if item.starts_at <= clock else 0), item.starts_at

    ahead = sorted({away(item) for item in asked})
    following = [item for item in asked if ahead and away(item) == ahead[0]]
    later = [item for item in asked if away(item) in ahead[1:2]] if _AFTER_NEXT.search(message) else []
    if not following:
        return _classes(week, Lookup(tool="timetable", labs_only=True))
    shown = [*running, *following, *later]
    sources = week.sources(shown, list(map(week.line, shown)))
    marks, lines = _marks(sources), []

    def say(item: TimetableEntry) -> str:
        return f"**{week.name(item)}**, {span(item)}{_place_and_teacher(item)}"

    if running:
        lines.append(f"{week.who} has this class now: {listed([say(item) for item in running])}. {marks}")
    elif _RIGHT_NOW.search(message):
        lines.append(f"{week.who} has no class right now. {marks}")

    def day_of(item: TimetableEntry) -> str:
        name = DAYS[item.weekday]
        return {0: "today", 1: f"tomorrow ({name})"}.get(away(item)[0], f"on {name}")

    kind = "lab" if "lab" in message else "class"
    lines.append(f"The next {kind} is {day_of(following[0])}: {listed([say(item) for item in following])}. {marks}")
    if later:
        when = "" if away(later[0])[0] == ahead[0][0] else f", {day_of(later[0])}"
        lines.append(f"The {kind} after it{when}: {listed([say(item) for item in later])}. {marks}")
    if bare := [week.name(item) for item in [*following, *later] if not _place_and_teacher(item)]:
        lines.append(f"The timetable names no room and no teacher for {listed(list(dict.fromkeys(bare)))}.")
    elif _WHERE.search(message) and (silent := [week.name(item) for item in following if not item.room]):
        lines.append(f"The timetable doesn't state the room of {listed(silent)}.")
    lines.append("This is the regular timetable. A holiday or a changed day in the calendar can differ.")
    return Found(sources, direct="\n\n".join(lines), settled=True)


async def _weeks(db: AsyncSession, user: CurrentUser, query: Select[Any]) -> list[Week]:
    entry = TimetableEntry
    query = query.order_by(entry.section, entry.weekday, entry.starts_at)
    weeks: dict[str, Week] = {}
    for item, document in await db.execute(query.with_only_columns(entry, Document)):
        start = Week(item.degree, item.department_code, item.section, item.semester, document)
        weeks.setdefault(item.section, start).classes.append(item)
    codes = {item.course_code for week in weeks.values() for item in week.classes if item.course_code}
    names = await _course_names(db, user, codes)
    for week in weeks.values():
        week.names = names
    return list(weeks.values())


async def _course_names(db: AsyncSession, user: CurrentUser, codes: set[str]) -> dict[str, str]:
    rows = await db.execute(
        select(CurriculumCourse.course_code, CurriculumCourse.course_name)
        .join(Document, Document.id == CurriculumCourse.document_id)
        .where(reader_scope(user), CurriculumCourse.course_code.in_(codes))
        .order_by(CurriculumCourse.regulation_year)
    )
    return {code: name for code, name in rows}


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("&", "and"))


_SMALL = {"and", "for", "of", "the", "in", "to", "on", "with", "an"}
_COUNTS = re.compile(r"\b(?:\d+|[IVX]+)\b")
_AS_NUMBER = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5", "VI": "6"}
_PLACE_IN_FRONT = re.compile(r"^(?:PE|OE|FE)[\s-]*(?:\d|I{1,3})?\s*:\s*")


def _small_letters(name: str) -> str:
    """ "ENVIRONMENTAL SCIENCE AND SUSTAINABILITY" as other names are written."""
    if not name.isupper() or " " not in name:
        return name
    words = [word if _COUNTS.fullmatch(word) or len(word) == 1 else word.capitalize() for word in name.split()]
    return " ".join(word.lower() if at and word.lower() in _SMALL else word for at, word in enumerate(words))


def shown(title: str, code: str | None, official: str | None) -> str:
    """A class as its timetable prints it. The curriculum gives the name where only a code, a short form or a slip of
    the pen stands. A name that says something else is kept."""
    title = _PLACE_IN_FRONT.sub("", title)
    if not official or not code:
        return title
    official = _small_letters(official)
    if official.lower() in title.lower():
        return title
    if title.startswith(code):
        behind = title[len(code) :].strip(" -\u2013:")
        return f"{official} {behind}".strip()
    plain = re.split(r" \(Lab\)| \u2013 ", title)[0]
    said, meant = _letters(plain), _letters(official)
    numbers = [[_AS_NUMBER.get(one, one) for one in _COUNTS.findall(name)] for name in (plain, official)]
    alike = numbers[0] == numbers[1] and SequenceMatcher(None, said, meant).ratio() >= 0.9
    if alike or (len(said) >= 4 and not numbers[0] and said in meant):
        lab, note = title.endswith(" (Lab)"), title[len(plain) :].removesuffix(" (Lab)")
        note = "" if _letters(note) in meant else note  # The end of the name, or its number once more.
        return f"{official}{note}{' (Lab)' * lab}"
    return title


def _plain_title(item: TimetableEntry) -> str:
    return re.split(r" \(Lab\)| \u2013 ", item.title)[0]


def span(item: TimetableEntry) -> str:
    return f"{item.starts_at:%H:%M} to {item.ends_at:%H:%M}"


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def during(starts: time, ends: time, window: Window | None) -> bool:
    if window is None:
        return True
    shared = min(_minutes(ends), _minutes(window[1])) - max(_minutes(starts), _minutes(window[0]))
    return shared >= MIN_OVERLAP_MINUTES


def _starts_soon(moment: time, slots: list[dict[str, Any]]) -> Window | None:
    """ "At 2" means the class that starts at 14:05, not the last minutes of the lunch break."""
    windows = [(time.fromisoformat(slot["starts"]), time.fromisoformat(slot["ends"])) for slot in slots]
    inside = [slot for slot, (starts, ends) in zip(slots, windows, strict=True) if starts <= moment < ends]
    if moment.minute not in (0, 30) and any(not slot["pause"] for slot in inside):
        return None  # At 11:33 the class till 11:35 still runs.
    return next((window for window in windows if 0 < _minutes(window[0]) - _minutes(moment) <= ALMOST), None)


def window_of(wanted: Lookup, slots: list[dict[str, Any]]) -> tuple[Window | None, str]:
    """The part of the day asked about, and how to say it."""
    if wanted.slot is not None:
        slot = next((slot for slot in slots if slot["number"] == wanted.slot), None)
        if slot is None:
            return None, ""
        window = time.fromisoformat(slot["starts"]), time.fromisoformat(slot["ends"])
        return window, f" in slot {wanted.slot} ({slot['starts']} to {slot['ends']})"
    if wanted.at:
        moment = time.fromisoformat(wanted.at)
        if soon := _starts_soon(moment, slots):
            return soon, f" at {soon[0]:%H:%M}"
        for slot in slots:
            window = time.fromisoformat(slot["starts"]), time.fromisoformat(slot["ends"])
            if window[0] <= moment < window[1]:
                return window, f" at {wanted.at}"
    if not wanted.after and not wanted.before:
        return None, ""
    window = time.fromisoformat(wanted.after or "00:00"), time.fromisoformat(wanted.before or "23:59")
    if wanted.after and wanted.before:
        return window, f" between {wanted.after} and {wanted.before}"
    return window, f" after {wanted.after}" if wanted.after else f" before {wanted.before}"


def days_of(wanted: Lookup) -> list[int]:
    return [DAYS.index(day.capitalize()) for day in wanted.weekdays]


def _marks(sources: list[Any]) -> str:
    return "".join(f"[{number}]" for number in range(1, len(sources) + 1))


def table(heads: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
    return lines + ["| " + " | ".join(cell.replace("|", "/") for cell in row) + " |" for row in rows]


def _classes(week: Week, wanted: Lookup, who: bool = False, where: bool = False) -> Found:
    """The classes that fit. The teachers have a column when they are asked for, and are always named for a few."""
    shown, problem, unsure = week.classes, "", False
    window, when = window_of(wanted, week.slots)
    if wanted.slot is not None and window is None:
        return Found(missing=f"The timetable of {week.who} has no slot {wanted.slot}", final=True)
    if wanted.course:
        shown = week.matching(wanted.course)
        if not shown:
            problem, shown = f"No class named {wanted.course} is in the timetable of {week.who}.", week.classes
            unsure = True
    if wanted.labs_only:
        labs = [item for item in shown if item.is_lab]
        problem = problem or ("" if labs else "None of these classes is marked as a lab.")
        shown = labs or shown
    if days := days_of(wanted):
        asked = listed([DAYS[day] for day in days])
        on_days = [item for item in shown if item.weekday in days]
        what = "lab" if wanted.labs_only or (wanted.course and all(item.is_lab for item in shown)) else "class"
        what = f"{_plain_title(shown[0])} {what}" if wanted.course and not unsure else what
        problem = problem or ("" if on_days else f"{week.who} has no {what} on {asked}.")
        if not wanted.course and not wanted.labs_only and not on_days:
            text = f"{week.who} has no classes on {asked}."
            return Found(week.sources([], [text]), direct=f"{text} [1]", settled=True)
        shown = on_days or shown
    if window:
        then = [item for item in shown if during(item.starts_at, item.ends_at, window)]
        on = f" on {listed([DAYS[day] for day in days])}" if days else ""
        problem = problem or ("" if then else f"{week.who} has no class{on}{when}.")
        shown = then or shown
    note = problem or f"Listed: {'labs' if wanted.labs_only else 'classes'}{when}."
    sources = week.sources(shown, [note, *map(week.line, shown)])
    marks = _marks(sources)
    on = listed(list(dict.fromkeys(DAYS[item.weekday] for item in shown)))
    if problem:
        opening = f"{problem} Here is what it does have: {marks}"
    elif wanted.course:
        name = _plain_title(shown[0])
        kind = " lab" if all(item.is_lab for item in shown) and "lab" not in name.lower() else ""
        opening = f"{week.who} has {name}{kind} on {on}{when}: {marks}"
    elif wanted.labs_only:
        opening = f"{week.who} has labs on {on}{when}: {marks}"
    elif wanted.weekdays or window:
        what = f"this {week.edge} class" if week.edge else "these classes"
        opening = f"{week.who} has {what} on {on}{when}: {marks}"
    else:
        opening = f"The week of {week.who}: {marks}"
    if len(shown) <= 3:
        lines = [
            f"- **{DAYS[item.weekday]}**, {span(item)}: {week.name(item)}{_place_and_teacher(item)}" for item in shown
        ]
        silent = [
            f"{'room' if where and not item.room else 'teacher'} of {week.name(item)}"
            for item in shown
            if (where and not item.room and not item.is_lab) or (who and not item.faculty)
        ]
        if silent and not problem:
            lines += ["", f"The timetable doesn't state the {listed(list(dict.fromkeys(silent)))}."]
    else:
        rows, previous = [], -1
        for item in shown:
            day = f"**{DAYS[item.weekday]}**" if item.weekday != previous else ""
            rows.append([day, span(item), week.name(item), item.room or "", *([item.faculty or ""] if who else [])])
            previous = item.weekday
        heads = ["Day", "Time", "Class", "Room", *(["Teacher"] if who else [])]
        if len({item.weekday for item in shown}) == 1:
            heads, rows = heads[1:], [row[1:] for row in rows]
        lines = table(heads, rows)
    text = "\n".join([opening, "", *lines])
    if any(item.is_lab and not item.room for item in shown):
        text += "\n\nThe timetable doesn't state the room of every lab."
    return Found(sources, direct=text, unsure=unsure)


@dataclass
class Gap:
    """Free time between two classes."""

    starts: str
    ends: str
    slots: list[int]

    def __str__(self) -> str:
        label = f" (slots {listed(self.slots)})" if len(self.slots) > 1 else ""
        return f"{self.starts} to {self.ends}{label or (f' (slot {self.slots[0]})' if self.slots else '')}"


def gaps(week: Week, day: int, window: Window | None) -> tuple[list[Gap], list[str]]:
    """Free time and breaks of one day. Neighbouring free slots are joined."""
    taken = [item for item in week.classes if item.weekday == day]
    free: list[Gap] = []
    pauses = []
    for slot in week.slots:
        starts, ends = time.fromisoformat(slot["starts"]), time.fromisoformat(slot["ends"])
        if not during(starts, ends, window) and window is not None:
            continue
        if any(item.starts_at < ends and starts < item.ends_at for item in taken):
            continue
        if day in slot["pause"]:
            pauses.append(f"{slot['starts']} to {slot['ends']}")
            continue
        if not free or free[-1].ends != slot["starts"]:
            free.append(Gap(slot["starts"], slot["starts"], []))
        free[-1].ends = slot["ends"]
        free[-1].slots += [slot["number"]] if slot["number"] else []
    return free, pauses


def free_periods(week: Week, day: int, window: Window | None) -> tuple[list[str], list[str]]:
    free, pauses = gaps(week, day, window)
    return [str(gap) for gap in free], pauses


def _free(week: Week, wanted: Lookup) -> Found:
    if not week.slots:
        return _classes(week, wanted)
    window, when = window_of(wanted, week.slots)
    days = days_of(wanted) or sorted({item.weekday for item in week.classes})
    found = {day: free_periods(week, day, window) for day in days}
    if len(days) == 1:
        free, pauses = found[days[0]]
        day = DAYS[days[0]]
        if free:
            lines = [f"{week.who} is free on {day}{when} at: [1]", "", *(f"- {period}" for period in free)]
        else:
            lines = [f"{week.who} has no free slot on {day}{when}. [1]"]
            held = [item for item in week.classes if item.weekday == days[0]]
            held = [item for item in held if window and during(item.starts_at, item.ends_at, window)]
            lines += ["", *(f"- {span(item)}: {week.name(item)}" for item in held)] if held else []
        if pauses:
            lines += ["", f"Breaks: {listed(pauses)}."]
    else:
        rows = [[f"**{DAYS[day]}**", "; ".join(free) or "None"] for day, (free, _) in found.items()]
        lines = [f"The free slots of {week.who}{when}: [1]", "", *table(["Day", "Free"], rows)]
    taken = [item for item in week.classes if item.weekday in days]
    return Found(week.sources([], [*lines, *map(week.line, taken)]), direct="\n".join(lines), settled=True)


def _staff(week: Week, wanted: Lookup) -> Found:
    shown = week.matching(wanted.course) if wanted.course else [item for item in week.classes if item.course_code]
    advisors = week.details.get("advisors") or {"names": [], "emails": []}
    lines = []
    if wanted.course and not shown:
        lines.append(f"No class named {wanted.course} is in the timetable of {week.who}.")
    people = list(dict.fromkeys((_plain_title(item), item.is_lab, item.faculty, item.helpers) for item in shown))
    helpers = {name: helpers for name, is_lab, _, helpers in people if is_lab and helpers}
    teachers: dict[str, list[str]] = {}
    for name, _, faculty, _ in people:
        teachers.setdefault(name, [])
        if faculty and faculty not in teachers[name]:
            teachers[name].append(faculty)
    if wanted.course and shown:
        for name, who in teachers.items():
            if who:
                lines.append(f"{name} for {week.who} is taught by **{listed(who)}**.")
            else:
                lines.append(f"The timetable of {week.who} doesn't say who teaches {name}.")
            if name in helpers:
                lines.append(f"Assisting in the lab: {helpers[name]}.")
    elif shown and wanted.about == "faculty":
        rows = [[name, listed(who) if who else "Not stated"] for name, who in teachers.items()]
        lines.append("\n".join([f"Who teaches {week.who}:", "", *table(["Course", "Faculty"], rows)]))
    if wanted.about == "contact":
        if wanted.course:
            lines.append("The timetable doesn't give their phone number or email.")
        if advisors["names"]:
            emails = f" ({listed(advisors['emails'])})" if advisors["emails"] else ""
            text = f"The class advisors are {listed(advisors['names'])}{emails}"
            lines.append(text + (", who can help you reach them." if wanted.course else "."))
    if not lines:
        return Found(missing=f"The timetable of {week.who} doesn't name them", final=True)
    sources = week.sources(shown if wanted.course else [], [*lines, *map(week.line, shown)])
    lines[0] = (
        lines[0].replace(":\n", f": {_marks(sources)}\n", 1) if "\n" in lines[0] else f"{lines[0]} {_marks(sources)}"
    )
    return Found(sources, direct="\n\n".join(lines), settled=True, unsure=bool(wanted.course) and not shown)


def _compare(group: str, weeks: list[Week], wanted: Lookup) -> Found:
    """Which sections have, or don't have, a class at some time."""
    window, when = window_of(wanted, next((week.slots for week in weeks if week.slots), []))
    if wanted.slot is not None and window is None:
        return Found(missing=f"The timetables of {group} have no slot {wanted.slot}", final=True)
    days = days_of(wanted)
    if wanted.free and not days:
        return Found(ask="On which day?", choices=[f"On {day}" for day in DAYS[1:6]])
    on = f" on {listed([DAYS[day] for day in days])}" if days else ""
    busy: dict[str, list[TimetableEntry]] = {}
    for week in weeks:
        classes = week.matching(wanted.course) if wanted.course else week.classes
        busy[week.section] = [
            item
            for item in classes
            if (not days or item.weekday in days)
            and during(item.starts_at, item.ends_at, window)
            and (item.is_lab or not wanted.labs_only)
        ]
    none = [week.section for week in weeks if not busy[week.section]]
    some = [week.section for week in weeks if busy[week.section]]
    if sum(map(len, busy.values())) > MAX_ROWS and not days:
        return Found(ask="That is a long list. On which day?", choices=[f"On {day}" for day in DAYS[1:6]])
    number = {week.section: place for place, week in enumerate(weeks, 1)}

    def sections(names: list[str]) -> str:
        marks = "".join(f"[{number[name]}]" for name in names)
        return f"**{'section' if len(names) == 1 else 'sections'} {listed(names)}** {marks}"

    kind = "lab" if wanted.labs_only or _IS_LAB.search(f" {wanted.course or ''}") else "class"
    if wanted.course:
        course = next((_plain_title(item) for week in weeks for item in week.matching(wanted.course or "")), None)
        kind = f"{course or wanted.course} {kind}"
    a_class = f"{'an' if kind[0].lower() in 'aeiou' else 'a'} {kind}"
    if not some:
        text = f"No section of {group} has {a_class}{on}{when}. {''.join(f'[{place}]' for place in number.values())}"
    elif wanted.free and none:
        text = f"In {group}, {sections(none)} {'has' if len(none) == 1 else 'have'} no {kind}{on}{when}."
    elif wanted.free:
        text = f"Every section of {group} has {a_class}{on}{when}."
    else:
        text = f"In {group}, {sections(some)} {'has' if len(some) == 1 else 'have'} {a_class}{on}{when}."
    rows = []
    by_section = {week.section: week for week in weeks}
    for section in some:
        for place, item in enumerate(busy[section]):
            label = f"**{section}** [{number[section]}]" if place == 0 else ""
            day = [] if len(days) == 1 else [DAYS[item.weekday]]
            rows.append([label, *day, span(item), by_section[section].name(item), item.room or ""])
    lines = [text]
    if rows and len(rows) <= MAX_ROWS:
        heads = ["Section", *([] if len(days) == 1 else ["Day"]), "Time", "Class", "Room"]
        lines += ["", *(["The others have:", ""] if wanted.free and none else []), *table(heads, rows)]
    sources = []
    for week in weeks:
        has = busy[week.section]
        said = f"Asked: {kind}{on}{when}." + ("" if has else " Nothing is scheduled then.")
        sources += week.sources([], [said, *map(week.line, has)])
    unknown = bool(wanted.course) and not any(week.matching(wanted.course) for week in weeks if wanted.course)
    return Found(sources, direct="\n".join(lines), settled=True, unsure=unknown)
