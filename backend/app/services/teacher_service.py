"""One teacher's week, put together from the timetables of every class they teach."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Any, cast

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CurriculumCourse, Document, TimetableEntry
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services import course_names
from app.services.lookup_service import DAYS, Found, evidence_from, listed
from app.services.rbac import reader_scope
from app.services.search_service import Evidence
from app.services.timetable_service import (
    INDIA,
    Week,
    class_of,
    days_of,
    during,
    free_periods,
    programme_name,
    settle,
    span,
    table,
    window_of,
)

_TITLE = r"\b(?:dr|mr|mrs|ms|prof)\b"
_NOT_A_NAME = {"faculty", "cir", "phd", "scholar", "department", "staff", "new", "tba"}
# Words that ask about somebody's hours. Without one, a name can be part of anything.
_HOURS = re.compile(
    r"\b(?:free|available|availability|busy|class(?:es)?|hours?|hrs?|periods?|slots?|time\s?tables?|schedule|labs?"
    r"|teach(?:es|ing)?|tak(?:e|es|ing)|handl(?:e|es|ing)|working|where|meet|catch|find|now)\b"
)
_PRONOUN = re.compile(r"\b(?:he|she|him|her|his|they|them|their|sir|mam|ma'am|madam)\b")
_CLASS_NAMED = re.compile(
    r"\bsem(?:ester)?\s*-?\s*\d|\bsec(?:tion)?\s*-?\s*[a-h]\b|\b(?:cse|ece|eee|aie|mech|cys)[\s-]*[a-h]\b"
)
# Two letters after a name are initials, unless they are a word.
_SHORT_WORDS = set(
    "a i am an as at be by do dr go he hi if in is it me mr ms my no of ok on or pm so to up us we".split()
)
_FREE = re.compile(r"\b(?:free|available|availability|meet|catch|find)\b")
_NOW = re.compile(r"\b(?:right now|now|currently|at the moment)\b")
SIMILAR = 0.87
Held = tuple[TimetableEntry, Document, bool]
NOTE = "This comes from the class timetables, so meetings and other duties are not in it."


@dataclass
class Person:
    name: str
    words: frozenset[str]
    initials: frozenset[str]
    classes: list[Held] = field(default_factory=list)  # The flag: assists in the lab.


def people_in(value: str | None) -> list[tuple[str, frozenset[str], frozenset[str]]]:
    """ "Dr.Velraj T" and "Dr. T. Velraj" are one person: the same long words and the same initials."""
    text = re.sub(r"\([^)]*\)?|[*+]", " ", value or "")
    text = re.sub(rf"(?i)[;&,/]|(?={_TITLE})", "|", text)
    found = []
    for part in text.split("|"):
        plain = re.sub(rf"(?i){_TITLE}\.?", " ", part)
        words = re.findall(r"[a-z]+", plain.lower())
        long = frozenset(word for word in words if len(word) > 2) - _NOT_A_NAME
        if long:
            name = " ".join(re.sub(r"\.(?=\w)", ". ", part).split()).strip(" -.")
            found.append((name, long, frozenset("".join(word for word in words if len(word) <= 2))))
    return found


_IN_TITLE = re.compile(
    r"\b(?:Dr|Mr|Mrs|Ms|Prof)\b\.?\s*(?:(?!(?:AB|Res?pective|Cabin|Room|Lab|Computer|STUDIO|M\. ?Tech|B\. ?Tech"
    r"|Int|MSc|Dr|Mr|Mrs|Ms|Prof)\b)[A-Z][A-Za-z]*\b\.?(?!\d)[ .]*){1,5}"
)


def printed_in(title: str) -> str | None:
    """ "Turbulent Flows Dr. Anand Raj W401": some timetables print the teacher behind the course."""
    return ", ".join(" ".join(name.split()) for name in _IN_TITLE.findall(title)) or None


async def everyone(db: AsyncSession, user: CurrentUser) -> list[Person]:
    """All teachers with their classes. A session lives as long as one request, which may ask for them several times."""
    if (known := db.info.get(("teachers", user.id))) is None:
        known = db.info["teachers", user.id] = await _everyone(db, user)
    return cast(list[Person], known)


async def _everyone(db: AsyncSession, user: CurrentUser) -> list[Person]:
    entry = TimetableEntry
    rows = await db.execute(
        select(entry, Document)
        .join(Document, Document.id == entry.document_id)
        .where(reader_scope(user))
        .order_by(entry.weekday, entry.starts_at, entry.department_code, entry.semester, entry.section)
    )
    people: dict[tuple[frozenset[str], frozenset[str]], Person] = {}
    for item, document in rows:
        for names, assists in ((item.faculty or printed_in(item.title), False), (item.helpers, True)):
            for name, words, initials in people_in(names):
                person = people.setdefault((words, initials), Person(name, words, initials))
                person.name = max(person.name, name, key=len)
                person.classes.append((item, document, assists))
    return list(people.values())


def matching(text: str, people: list[Person]) -> list[Person]:
    """The people whose names are in the text. A small slip in the spelling is allowed."""
    said = [word for word in re.findall(r"[a-z]+", text.lower()) if word not in _NOT_A_NAME]
    long, short = {word for word in said if len(word) > 3}, {word for word in said if len(word) <= 2} - _SHORT_WORDS
    exact = [(len(person.words & long), person) for person in people]
    if not any(count for count, _ in exact):
        names = {word for person in people for word in person.words if len(word) >= 5}
        close = {
            name
            for name in names
            for word in long
            if len(word) >= 5 and SequenceMatcher(None, word, name).ratio() >= SIMILAR
        }
        exact = [(len(person.words & close), person) for person in people]
    most = max((count for count, _ in exact), default=0)
    if not most:
        return []
    found = [person for count, person in exact if count == most]
    letters = set("".join(short))
    return [person for person in found if person.initials and person.initials <= letters] or found


# "My os teacher", "our maths sir" and "the daa mam".
OF_COURSE = re.compile(
    r"(?:^(?!(?:where|wheres|who|whos|what|which|when|how|is|are|can|does|do|did|tell|give|show|find|get|i|we|cabin"
    r"|room|e-?mail|mail|phone|number|contact|name|extension|details)\b)"
    r"|\b(?:my|our|the|is|of) )(?P<course>(?!and\b)(?:(?!(?:class|own|other|new|same|common|my|our|the|me|us|their"
    r"|subjects?|courses?|semester|sem|free|every|all)\b)[a-z0-9&]+ ){1,5}?)"
    r"(?:teacher|faculty|sir|mam|madam|professor|prof|staff|lecturer)\b(?!s\b)|\b(?P<short>[a-z]+) (?:sir|mam|madam)\b"
)


async def of_course(db: AsyncSession, user: CurrentUser, week: Week, course: str) -> Person | None:
    """Who gives the lectures of a course in one class, or its labs when no lecturer is printed."""
    held = [item for item in week.matching(course) if item.faculty]
    held = [item for item in held if not item.is_lab] or held
    named = people_in(held[0].faculty) if held else []
    known = await everyone(db, user) if named else []
    return next((person for person in known if (person.words, person.initials) == named[0][1:]), None)


async def of_own_course(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Person | None:
    """ "When is my os teacher free": the name is in the timetable of the reader's class."""
    if not (named := OF_COURSE.search(text)) or not (user.department_code and user.batch_year and user.section):
        return None
    weeks, _ = await class_of(db, user, Lookup(tool="timetable"), today)
    course = (named["course"] or named["short"]).strip()
    return await of_course(db, user, weeks[0], course) if weeks else None


async def asked_about(
    db: AsyncSession, user: CurrentUser, message: str, previous: dict[str, Any] | None, today: date
) -> Lookup | None:
    """The lookup for "is velraj free on friday slot 4", and for "and on monday?" or "does he have class?" after it."""
    text = " ".join(message.lower().replace("\u2019", "'").split())
    before = previous if previous and previous.get("teacher") else None
    if not _HOURS.search(text) and before is None:
        return None
    wanted = settle(Lookup(tool="timetable"), message, today)
    wanted = wanted.model_copy(update={"free": bool(_FREE.search(text)), "all_sections": False})
    now = datetime.now(INDIA)
    if _NOW.search(text) and not wanted.weekdays:
        wanted = wanted.model_copy(update={"weekdays": [f"{now:%A}".lower()], "at": wanted.at or f"{now:%H:%M}"})
    # Words of the question itself are no names.
    if _HOURS.search(text) and (found := matching(re.sub(_HOURS, " ", text), await everyone(db, user))):
        said = " ".join(re.findall(r"[a-z]+", text))
        name = found[0].name if len(found) == 1 else said
        return wanted.model_copy(update={"teacher": name})
    if _FREE.search(text) and (teacher := await of_own_course(db, user, text, today)):
        return wanted.model_copy(update={"teacher": teacher.name})
    if before is None:
        return None
    timed = wanted.slot is not None or wanted.at or wanted.after or wanted.before
    short = len(text.split()) <= 6 and (wanted.weekdays or timed) and not _CLASS_NAMED.search(text)
    if not (_PRONOUN.search(text) or short):
        return None
    changes: dict[str, Any] = {"teacher": before["teacher"]}
    if not wanted.weekdays:
        changes["weekdays"] = before.get("weekdays", [])
        if not timed:
            changes |= {key: before.get(key) for key in ("slot", "at", "after", "before")}
    return Lookup.model_validate({**wanted.model_dump(), **changes})


def asks_hours(text: str) -> bool:
    return (
        re.search(r"\b(?:free|available|availability|busy|class(?:es)?|time ?tables?|schedule|slots?)\b", text)
        is not None
    )


async def hours_of(db: AsyncSession, user: CurrentUser, name: str, message: str, today: date) -> Found | None:
    """The hours of one person who is named in another book, when the timetables name exactly one such person."""
    asked = people_in(name)
    people = [one for one in await everyone(db, user) if asked and (one.words, one.initials) == asked[0][1:]]
    if len(people) != 1:
        return None
    text = " ".join(message.lower().split())
    wanted = settle(Lookup(tool="timetable"), message, today)
    wanted = wanted.model_copy(update={"free": bool(_FREE.search(text)), "all_sections": False})
    if _NOW.search(text) and not wanted.weekdays:
        now = datetime.now(INDIA)
        wanted = wanted.model_copy(update={"weekdays": [f"{now:%A}".lower()], "at": wanted.at or f"{now:%H:%M}"})
    return _hours(people[0], wanted)


async def hours(db: AsyncSession, user: CurrentUser, wanted: Lookup) -> Found:
    known = await everyone(db, user)
    asked = people_in(wanted.teacher)
    people = [person for person in known if asked and (person.words, person.initials) == asked[0][1:]]
    people = people or matching(wanted.teacher or "", known)
    if not people:
        problem = f"No teacher called {wanted.teacher} is in the class timetables that have been added"
        return Found(missing=problem, final=True)
    if len(people) > 1:
        names = sorted(person.name for person in people)
        choices = [f"{name} timetable" for name in names[:6]]
        return Found(ask=f"Which teacher: {listed(names[:8], 'or')}?", choices=choices)
    return _hours(people[0], wanted)


def _hours(person: Person, wanted: Lookup) -> Found:
    documents = {document.id: document for _, document, _ in person.classes}
    details = [document.metadata_json.get("extraction") or {} for document in documents.values()]
    slots: list[dict[str, Any]] = next((item["slots"] for item in details if item.get("slots")), [])
    window, when = window_of(wanted, slots)
    if wanted.slot is not None and window is None:
        return Found(missing=f"The timetables have no slot {wanted.slot}", final=True)
    days = days_of(wanted)
    on = f" on {listed([DAYS[day] for day in days])}" if days else ""
    held = [row for row in person.classes if not days or row[0].weekday in days]
    then = [row for row in held if during(row[0].starts_at, row[0].ends_at, window)]
    number = {document_id: place for place, document_id in enumerate(dict.fromkeys(r[1].id for r in held), 1)}
    if not number:
        number = {document_id: place for place, document_id in enumerate(documents, 1)}

    def rows_of(rows: list[Held]) -> list[str]:
        # Classes taken together by several sections are printed once in each of their timetables.
        together: dict[tuple[Any, ...], list[tuple[TimetableEntry, Document]]] = {}
        for item, document, assists in rows:
            key = (item.weekday, item.starts_at, item.ends_at, item.course_code or item.title, assists)
            together.setdefault(key, []).append((item, document))
        lines: list[list[str]] = []
        last = -1
        for (weekday, *_, assists), group in together.items():
            item = group[0][0]
            who = ", ".join(f"{i.department_code} {i.section} sem {i.semester} [{number[d.id]}]" for i, d in group)
            day = [] if len(days) == 1 else [f"**{DAYS[weekday]}**" if weekday != last else ""]
            title = item.title + (" (assists)" if assists else "")
            lines.append([*day, span(item), title, who, item.room or ""])
            last = weekday
        return table([*([] if len(days) == 1 else ["Day"]), "Time", "Class", "For", "Room"], lines)

    marks = "".join(f"[{place}]" for place in list(number.values())[:8])
    if window and then:
        lines = [f"**{person.name}** has a class{on}{when}:", "", *rows_of(then)]
    elif window:
        lines = [f"**{person.name}** has no class{on}{when}. {marks}"]
        if days and held:
            lines += ["", f"Their classes{on}:", "", *rows_of(held)]
    elif not held:
        lines = [f"**{person.name}** has no classes{on}. {marks}"]
    elif wanted.free and slots:
        week = Week("", "", "", 0, person.classes[0][1], [item for item, _, _ in person.classes])
        free = [(day, free_periods(week, day, None)[0]) for day in days or range(1, 6)]
        lines = [f"**{person.name}** has no class at these times: {marks}", ""]
        lines += [f"- **{DAYS[day]}**: {'; '.join(periods) or 'none'}" for day, periods in free]
        lines += ["", f"Their classes{on}:", "", *rows_of(held)]
    else:
        lines = [f"The classes of **{person.name}**{on}:", "", *rows_of(held)]
    lines += ["", NOTE]
    asked = [f"{person.name}{on}{when}", *(line for line in lines if line.startswith("- "))]
    evidence = []
    for document_id in list(number)[:8]:
        own = [
            f"{DAYS[item.weekday]} {span(item)}: {item.title}, room {item.room or 'not stated'}, {item.faculty or ''}"
            for item, document, _ in held
            if document.id == document_id
        ]
        content = "\n".join([*asked, *(own or [f"No class{on}."])])
        evidence.append(evidence_from(documents[document_id], 1, "Class timetable", content))
    text = "\n".join(lines)
    text = re.sub(r" \[(\d+)\]", lambda mark: mark[0] if int(mark[1]) <= 8 else "", text)
    return Found(evidence, direct=text, settled=True)


MOST_CLASSES = 12


async def in_other_classes(db: AsyncSession, user: CurrentUser, wanted: Lookup, today: date) -> Found | None:
    """A course that the reader's own class doesn't have now: the classes that do, with their teachers."""
    asked = re.sub(r" (?:theory|labs?|laboratory|class(?:es)?)$", "", (wanted.course or "").lower().strip())
    programme = wanted.programme or user.department_code
    named: list[course_names.Course] = []
    for code in dict.fromkeys([programme, None]):
        match = course_names.find(asked, await course_names.courses_of(db, user, code), lambda word: False)
        if match.sure >= 2 and match.text.strip() == "@":
            named = course_names.meant(match.courses, user.regulation_year, None)
            break
    if not named:
        return None
    names = {course.plain: course for course in named}
    plain = {re.sub(r"[^a-z0-9]+", " ", name) for name in names}
    entry = TimetableEntry
    title = func.regexp_replace(func.lower(func.replace(entry.title, "&", "and")), "[^a-z0-9]+", " ", "g")
    rows = await db.execute(
        select(entry, Document)
        .join(Document, Document.id == entry.document_id)
        .where(
            reader_scope(user),
            or_(entry.course_code.in_([course.code for course in named]), *(title.like(f"{one}%") for one in plain)),
        )
        .order_by(entry.semester, entry.section, entry.is_lab)
    )
    held: dict[tuple[str, str, int, str], tuple[TimetableEntry, Document, list[str]]] = {}
    for item, document in rows:
        key = (item.degree, item.department_code, item.semester, item.section)
        one = held.setdefault(key, (item, document, []))
        for name, *_ in people_in(item.faculty or printed_in(item.title)):
            if name not in one[2]:
                one[2].append(name)
    own = {key: one for key, one in held.items() if key[0] == "BTech" and key[1] == programme}
    course = named[0]
    evidence: list[Evidence] = []
    where = "" if course.semester is None else f" It is a semester {course.semester} course"
    if where:
        row = await db.execute(
            select(CurriculumCourse, Document)
            .join(Document, Document.id == CurriculumCourse.document_id)
            .where(
                reader_scope(user),
                CurriculumCourse.course_code == course.code,
                CurriculumCourse.department_code == course.programme,
                CurriculumCourse.regulation_year == course.regulation,
            )
            .limit(1)
        )
        if printed := row.first():
            line = f"{printed[0].course_code} {printed[0].course_name}: semester {printed[0].semester}"
            evidence.append(evidence_from(printed[1], printed[0].source_page or 1, "Course list", line))
            where += f" in the {course.programme} {course.regulation} curriculum. [1]"
    group = f"{programme_name('BTech', programme)} class" if programme else "class"
    if not held:
        so = "so none names a teacher for it now" if wanted.about == "faculty" else "so it has no classes now"
        text = f"No class timetable of this semester has **{course.name}**, {so}.{where}"
        return Found(evidence, direct=text, settled=True, computed=True) if evidence else None
    shown = list((own or held).items())
    if own:
        opening = f"**{course.name}** isn't in your timetable now. These {group}es have it:"
        opening = opening if _is_own(user, programme) else f"These {group}es have **{course.name}** now:"
    else:
        opening = f"No {group} has **{course.name}** now.{where} These other classes have it:"
    lines = []
    for (degree, code, semester, section), (item, document, people) in shown[:MOST_CLASSES]:
        name = f"{programme_name(degree, code)} {section}, semester {semester}"
        said = f"{name}: {item.title}, {listed(people) if people else 'teacher not stated'}"
        evidence.append(evidence_from(document, item.details_page or 1, "Class timetable", said))
        who = listed(people) if people else "Not stated"
        lines.append([name, item.title.split(" (Lab)")[0], who, f"[{len(evidence)}]"])
    text = "\n".join([opening, "", *table(["Class", "Course", "Teacher", "Source"], lines)])
    if len(shown) > MOST_CLASSES:
        text += f"\n\n{len(shown) - MOST_CLASSES} more classes have it."
    return Found(evidence, direct=text, settled=True, computed=True)


def _is_own(user: CurrentUser, programme: str | None) -> bool:
    return bool(user.section and user.batch_year and programme == user.department_code)


async def free_teachers(db: AsyncSession, user: CurrentUser, wanted: Lookup, today: date) -> Found:
    """ "Which faculty is free now": the teachers of one class, with and without a class at that time."""
    weeks, problem = await class_of(db, user, wanted.model_copy(update={"all_sections": False}), today)
    if problem:
        return problem
    week, now = weeks[0], datetime.now(INDIA)
    if not (wanted.slot or wanted.at or wanted.after or wanted.before):
        wanted = wanted.model_copy(update={"at": f"{now:%H:%M}"})
    if not wanted.weekdays:
        wanted = wanted.model_copy(update={"weekdays": [f"{now:%A}".lower()]})
    window, when = window_of(wanted, week.slots)
    days = days_of(wanted)
    on = f" on {listed([DAYS[day] for day in days])}"
    if window is None:
        text = (
            f"The class timetables have no slot{on} at {wanted.at}, so no teacher of {week.who} has a class then. [1]"
        )
        return Found(week.sources([], [text]), direct=f"{text}\n\n{NOTE}", settled=True, computed=True)
    taught: dict[tuple[frozenset[str], frozenset[str]], list[str]] = {}
    for item in week.classes:
        for _, words, initials in people_in(item.faculty or printed_in(item.title)):
            title = re.split(r" \(Lab\)| \u2013 ", item.title)[0]
            if title not in taught.setdefault((words, initials), []):
                taught[(words, initials)].append(title)
    documents = {week.document.id: week.document}
    free, busy, said = [], [], []
    for person in await everyone(db, user):
        if (person.words, person.initials) not in taught:
            continue
        courses = listed(taught[(person.words, person.initials)])
        held = [one for one in person.classes if one[0].weekday in days]
        held = [one for one in held if during(one[0].starts_at, one[0].ends_at, window)]
        if not held:
            free.append(f"- **{person.name}** ({courses})")
            continue
        item, document, _ = held[0]
        documents.setdefault(document.id, document)
        place = list(documents).index(document.id) + 1
        where = f", {item.room}" if item.room else ""
        with_whom = f"{item.department_code} {item.section} semester {item.semester}"
        said.append(
            (document.id, f"{DAYS[item.weekday]} {span(item)}: {item.title}, {with_whom}{where}, {person.name}")
        )
        title = re.split(r" \(Lab\)| \u2013 ", item.title)[0]
        busy.append(f"- **{person.name}** ({courses}): {title} with {with_whom}, {span(item)}{where} [{place}]")
    if not free and not busy:
        return Found(missing=f"The timetable of {week.who} doesn't name its teachers", final=True)
    lines = [f"These teachers of {week.who} have no class{on}{when}: [1]", "", *free] if free else []
    lines += ["", "These have one:", "", *busy] if busy and free else busy
    if not free:
        lines = [f"Every teacher of {week.who} has a class{on}{when}: [1]", "", *busy]
    evidence = []
    for document_id, document in documents.items():
        own = [line for one, line in said if one == document_id]
        named = [f"{', '.join(titles)}: {' '.join(words)}" for (words, _), titles in taught.items()]
        content = "\n".join([f"{on}{when}", *own, *(named if document_id == week.document.id else [])])
        evidence.append(evidence_from(document, 1, "Class timetable", content))
    return Found(evidence, direct="\n".join([*lines, "", NOTE]).strip(), settled=True, computed=True)
