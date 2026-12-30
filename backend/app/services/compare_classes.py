"""Several classes, teachers or days at once: common free time, the fullest day and who shares a teacher.

Every word has to be recognised, as in the other readers of the timetables. Anything else is left to them.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CurriculumCourse, Document, TimetableEntry
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services import (
    advisor_service,
    calendar_service,
    lookup_service,
    people_service,
    room_service,
    teacher_service,
)
from app.services.calendar_days import group_of
from app.services.lookup_service import DAYS, Found, evidence_from, listed, shifted
from app.services.question_parts import AND, PERSON
from app.services.quick_plan import CLOCK, CODES, NAMES, semester_in
from app.services.rbac import reader_scope
from app.services.search_service import Evidence
from app.services.timetable_service import (
    Week,
    class_of,
    days_of,
    during,
    gaps,
    programme_name,
    settle,
    span,
    table,
    window_of,
)

# "Cse b and a room" names one class.
_A = r"a(?!\s+(?:room|class ?room|free|common|time|slot|place|teacher|lab|hall|empty|day|good|meeting|quiz|test)\b)"
_LETTER = rf"(?:sec(?:tion)?\s*-?\s*)?(?:[b-h]|{_A})\b(?!['.])"
_SEMESTER = r"(?:s|sem(?:ester)?\s*-?\s*)[1-8]\b|[1-8](?:st|nd|rd|th)?\s+sem(?:ester)?\b"
_CLASS = rf"(?:(?:{_SEMESTER})\s+)?(?:{CODES})[\s-]*{_LETTER}(?:\s+(?:{_SEMESTER}))?"
_MORE = rf"(?:(?:{_SEMESTER})\s+)?(?:(?:{CODES})[\s-]*)?{_LETTER}(?:\s+(?:{_SEMESTER}))?"
_CLASSES = re.compile(rf"\b{_CLASS}(?:{AND}{_MORE})*|\bsec(?:tion)?s?\s*-?\s*(?:[b-h]|{_A})\b(?:{AND}{_LETTER})*")
_ONE_CLASS = re.compile(rf"(?:\b({CODES})[\s-]*)?(?:\bsec(?:tion)?s?\s*-?\s*)?\b([a-h])\b")
# A programme with one section is a class by itself.
_WHOLE_PROGRAMME = re.compile(rf"\b({CODES})\b(?:\s+(?:{_SEMESTER}))?")
_OWN = re.compile(
    r"\b(?:my|our) (?:own )?(?:class|section|batch|time ?table)\b|\b(?:me|us|mine|ours|myself|we|i)\b", re.IGNORECASE
)
_WHEN = re.compile(
    r"\b(?:day after tomorrow|today|tomorrow|tonight|(?:(?:this|next|coming|every|on) )?(?:sun|mon|tues|wednes|thurs"
    r"|fri|satur)days?|(?:(?:this|next|the|a|in|whole|per|each|every) )*week(?:ly|days?)?|right now|now"
    r"|(?:in the )?(?:morning|afternoon|evening)s?|slot \d{1,2}|\d{1,2}(?:st|nd|rd|th) (?:slot|hour|period)"
    r"|(?:after|before) lunch"
    rf"|(?:at|after|before|from|till|until|to|by|between|and) {CLOCK}|\d{{1,2}}(?:[:.]\d\d)? ?(?:am|pm))(?!\w)"
)
_WEEKDAY = r"(?:sun|mon|tues|wednes|thurs|fri|satur)days?"


@dataclass
class Party:
    """One class or one teacher with the whole week."""

    name: str
    week: Week
    teacher: bool = False
    sources: list[tuple[TimetableEntry, Document]] = field(default_factory=list)  # Of a teacher.

    def on(self, day: int) -> list[TimetableEntry]:
        """The classes of one day. Those held for several sections together count once."""
        held = {(item.starts_at, item.ends_at): item for item in self.week.classes if item.weekday == day}
        return [held[key] for key in sorted(held)]

    def cite(self, days: Sequence[int], said: str) -> list[Evidence]:
        shown = [item for item in self.week.classes if item.weekday in days]
        if not self.teacher:
            return self.week.sources([], [said, *map(self.week.line, shown)])
        documents = {document.id: document for item, document in self.sources if item.weekday in days}
        documents = documents or {self.week.document.id: self.week.document}
        found = []
        for document in list(documents.values())[:4]:
            own = [f"{DAYS[i.weekday]} {span(i)}: {i.title}" for i, one in self.sources if one.id == document.id]
            found.append(evidence_from(document, 1, "Class timetable", "\n".join([f"{self.name}. {said}", *own])))
        return found


@dataclass
class Cast:
    """Who a message is about, and the message with "@" in their places."""

    text: str
    classes: list[Lookup] = field(default_factory=list)
    teachers: list[teacher_service.Person] = field(default_factory=list)
    own: bool = False
    of_course: list[str] = field(default_factory=list)  # "My os teacher".

    def __len__(self) -> int:
        return len(self.classes) + len(self.teachers) + len(self.of_course) + self.own


async def cast_of(db: AsyncSession, user: CurrentUser, text: str, first_person: bool = True) -> Cast:
    """The classes and teachers that a message names. "We" and "I" stand for the reader's own class."""
    found = Cast(text)
    if re.search(r"\b(?:dr|prof|mr|mrs|ms)\b", text):
        known = await teacher_service.everyone(db, user)
        for named in reversed(list(re.finditer(rf"\b{PERSON}", found.text))):
            people = teacher_service.matching(named[0], known)
            if len(people) != 1:
                continue
            person = people[0]
            # "Dr rao tomorrow": what is no part of the name stays in the message.
            words = re.findall(r"[a-z]+", named[0])[1:]  # Without the title.
            rest = [word for word in words if word not in person.words and not set(word) <= person.initials]
            rest = [word for word in rest if not any(word[:4] == name[:4] for name in person.words)]
            found.text = f"{found.text[: named.start()]} @ {' '.join(rest)} {found.text[named.end() :]}"
            found.teachers.insert(0, person)
    if user.section:
        for one in teacher_service.OF_COURSE.finditer(found.text):
            found.of_course.append((one["course"] or one["short"]).strip())
        found.text = teacher_service.OF_COURSE.sub(" @ ", found.text)
    for listing in _CLASSES.finditer(found.text):
        numbers = [int(number) for number in re.findall(r"\d", " ".join(re.findall(_SEMESTER, listing[0])))]
        code, named_here = None, []
        for one in _ONE_CLASS.finditer(re.sub(_SEMESTER, " ", listing[0])):
            code = NAMES[one[1]] if one[1] else code
            named_here.append(Lookup(tool="timetable", programme=code, section=one[2].upper()))
        for place, wanted in enumerate(named_here):
            number = numbers[0] if len(numbers) == 1 else numbers[place] if place < len(numbers) else None
            found.classes.append(wanted.model_copy(update={"semester": number}))
    found.text = _CLASSES.sub(" @ ", found.text)
    for one in _WHOLE_PROGRAMME.finditer(found.text):
        said = re.search(r"\d", one[0])
        found.classes.append(Lookup(tool="timetable", programme=NAMES[one[1]], semester=int(said[0]) if said else None))
    found.text = _WHOLE_PROGRAMME.sub(" @ ", found.text)
    if first_person and _OWN.search(found.text):
        found.own = True
        found.text = _OWN.sub(" @ ", found.text)
    found.text = " ".join(found.text.split())
    return found


async def parties_of(db: AsyncSession, user: CurrentUser, cast: Cast, today: date) -> list[Party] | Found:
    """Their weeks, or what stands in the way."""
    own = lookup_service.current_semester(user.batch_year, today) if user.batch_year else None
    parties: list[Party] = []
    wanted = [*([Lookup(tool="timetable")] if cast.own or cast.of_course else []), *cast.classes]
    for one in wanted:
        if one.semester is None and own:
            # Classes that are compared are of one year, unless the message says otherwise.
            one = one.model_copy(update={"semester": own})
        if one.programme is None and one.section:
            one = one.model_copy(update={"programme": user.department_code})
        weeks, problem = await class_of(db, user, one, today)
        if problem:
            return problem
        week = weeks[0]
        parties.append(Party(f"{programme_name(week.degree, week.code)} {week.section}", week))
    people = list(cast.teachers)
    for course in cast.of_course:
        teacher = await teacher_service.of_course(db, user, parties[0].week, course)
        if teacher is None:
            return Found(missing=f"The timetable of {parties[0].name} doesn't name a {course} teacher", final=True)
        people.append(teacher)
    if cast.of_course and not cast.own:
        parties = parties[1:]
    for person in people:
        rows = [(item, document) for item, document, _ in person.classes]
        details = [row for row in rows if (row[1].metadata_json.get("extraction") or {}).get("slots")]
        week = Week("", "", "", 0, (details or rows)[0][1], [item for item, _ in rows])
        parties.append(Party(person.name, week, True, rows))
    unique = {(party.name, party.week.semester): party for party in parties}
    return list(unique.values())


def names_of(parties: Sequence[Party]) -> str:
    """ "CSE B and CSE E (semester 4)", or each with its semester when they differ."""
    semesters = {party.week.semester for party in parties if not party.teacher}
    if len(semesters) == 1:
        classes = [party.name for party in parties if not party.teacher]
        teachers = [f"**{party.name}**" for party in parties if party.teacher]
        together = f"{listed(classes)} (semester {semesters.pop()})"
        return listed([together, *teachers]) if teachers else together
    return listed([f"**{p.name}**" if p.teacher else f"{p.name} (semester {p.week.semester})" for p in parties])


def when_of(text: str, now: datetime) -> Lookup:
    """The days and the part of the day that a message names."""
    wanted = settle(Lookup(tool="timetable"), text, now.date()).model_copy(update={"all_sections": False})
    changes: dict[str, Any] = {}
    if between := re.search(rf"\b(?:between|from) {CLOCK} (?:and|to|till|until) {CLOCK}", text):
        changes = {"after": Lookup.clock(between[1]), "before": Lookup.clock(between[2]), "at": None}
    else:
        for name in ("after", "before"):
            if found := re.search(rf"\b{name} {CLOCK}", text):
                changes[name] = Lookup.clock(found[1])
    if re.search(r"\b(?:right )?now\b", text) and not wanted.weekdays:
        changes |= {"weekdays": [f"{now:%A}".lower()], "at": f"{now:%H:%M}"}
    return wanted.model_copy(update=changes)


def _lunch(parties: Sequence[Party]) -> tuple[str, str] | None:
    """The long break of the middle of the day."""
    for party in parties:
        for slot in party.week.slots:
            if slot["pause"] and "12:00" <= slot["starts"] <= "14:30":
                return slot["starts"], slot["ends"]
    return None


async def _on_that_day(
    db: AsyncSession, user: CurrentUser, text: str, wanted: Lookup, today: date
) -> tuple[Lookup, tuple[date, Any, bool] | None]:
    """A Saturday can follow Thursday's timetable, and a holiday has no classes."""
    special = await calendar_service.for_class(db, user, text, today, wanted.weekdays)
    if special and (follows := special[1].days[special[0]]["follows"]):
        wanted = wanted.model_copy(update={"weekdays": [follows.lower()]})
    return wanted, special


def _left(text: str, known: set[str]) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9']+", _WHEN.sub(" ", text)) if word not in known]


# ---------------------------------------------------------------------------------------------------------------------
# Free together


_FREE = re.compile(r"\bfree\b(?! elective)|\bgaps?\b|\bno class(?:es)?\b|\bavailable\b|\bmeet(?:ing)?\b")
_BOTH = re.compile(
    r"\b(?:both|common|mutual(?:ly)?|together|same time|overlap\w*|all (?:free|of us)|shar(?:e|es|ed|ing)|joint(?:ly)?"
    r"|combined|meet(?:ing)?|at once)\b"
)
_ROOM = re.compile(r"\b(?:class ?)?rooms?\b|\bhalls?\b|\bplaces?\b|\bwhere\b|\bvenues?\b")
# "When am i free on monday and which room is free then" is about one class and a room.
_EMPTY_ROOM = re.compile(r"\b(?:class ?)?rooms?\b|\bhalls?\b|\bvenues?\b")
_A_GAP = re.compile(r"\b(?:when|what time|slots?|periods?|hours?|gaps?|free time)\b")
_TOGETHER_WORDS = set(
    """when what which at is am are be can could will would the a an any all both of for in on to and or with between
    have has having do does time times timing timings slot slots period periods hour hours free common mutual
    mutually together same overlap overlapping gap gaps no not class classes available us find show give tell get
    list see please meet meeting arrange schedule fix combined joint jointly shared session sessions discussion
    place places room rooms classroom classrooms hall halls empty where venue then also want need wants project
    team group work study there during college their our students people everyone section sections where's who
    once each other so if that this how know when's there's and/or possible best good suggest maybe check combine
    practice event share shares sharing any our own then my friend friends friend's he she his her him they them it
    roommate roommates batchmate batchmates buddy guy guys from belongs belong sit go hang hangout play""".split()
)


async def _free_together(db: AsyncSession, user: CurrentUser, text: str, now: datetime) -> Found | None:
    """ "When are cse b and cse e both free tomorrow", with rooms that are empty then."""
    if not _FREE.search(text):
        return None
    cast = await cast_of(db, user, text)
    alone = len(cast) < 2
    if alone:
        joined = _EMPTY_ROOM.search(text) and _A_GAP.search(text)
        cast.own = not (cast.classes or cast.teachers)
    else:
        joined = _BOTH.search(text) or (
            re.search(r"\b(?:when|what time|(?:which|what|free|empty) (?:slots?|periods?|hours?|rooms?))\b", text)
            and re.search(r"@ (?:and|,|&|n|with) (?:@)|@ (?:are|have)\b|\bwhen @ (?:am |are |is )?free", cast.text)
        )
        joined = joined or re.search(r"@ (?:are |is |am )?free\b", cast.text)
    if not joined or _left(cast.text, _TOGETHER_WORDS):
        return None
    if cast.own and not (user.department_code and user.batch_year and user.section):
        return None
    parties = await parties_of(db, user, cast, now.date())
    if isinstance(parties, Found):
        return parties
    if len(parties) < 2 and not alone:
        return None
    wanted, special = await _on_that_day(db, user, text, when_of(text, now), now.date())
    if alone and (wanted.slot or wanted.at):
        return None  # "We have a gap at 2, which rooms are free" is about the rooms alone.
    if alone and not wanted.weekdays and 0 < (now.weekday() + 1) % 7 < 6:
        wanted = wanted.model_copy(update={"weekdays": [f"{now:%A}".lower()]})
    lunch = _lunch(parties)
    if lunch and re.search(r"\bafter lunch\b", text):
        wanted = wanted.model_copy(update={"after": lunch[1]})
    elif lunch and re.search(r"\bbefore lunch\b", text):
        wanted = wanted.model_copy(update={"before": lunch[0]})
    grid = next((party.week for party in parties if party.week.slots), None)
    if grid is None:
        return None
    everyone = Week("", "", "", 0, grid.document, [item for party in parties for item in party.week.classes])
    window, when = window_of(wanted, grid.slots)
    if wanted.slot is not None and window is None:
        return Found(missing=f"The timetables have no slot {wanted.slot}", final=True)
    days = days_of(wanted) or sorted({item.weekday for item in everyone.classes})
    who, asks_room = names_of(parties), _ROOM.search(text) is not None
    if len(days) == 1 and (wanted.slot or wanted.at) and window:
        found = _at_one_time(parties, days[0], window, when, who)
    elif len(days) == 1:
        found = await _on_one_day(db, user, parties, everyone, days[0], window, when, who, 4 if asks_room else 2)
    else:
        evidence, marks = _cited(parties, days, f"Free together{when}")
        rows = [[f"**{DAYS[day]}**", "; ".join(map(str, gaps(everyone, day, window)[0])) or "None"] for day in days]
        together = f"{who} is free" if alone else f"{who} are free together"
        said = [f"{together}{when} at: {marks}", "", *table(["Day", "Free"], rows)]
        found = Found(evidence, direct="\n".join(said), settled=True, computed=True)
        if asks_room:
            found.direct = f"{found.direct}\n\nName one day and I also list rooms without a class then."
    if special:
        found = calendar_service.add_to(found, *special, group=group_of(user.batch_year, now.date()))
    return found


def _cited(parties: Sequence[Party], days: Sequence[int], said: str) -> tuple[list[Evidence], str]:
    evidence = [source for party in parties for source in party.cite(days, said)]
    return evidence, "".join(f"[{number}]" for number in range(1, len(evidence) + 1))


def _at_one_time(parties: Sequence[Party], day: int, window: tuple[time, time], when: str, who: str) -> Found:
    evidence, marks = _cited(parties, [day], when.strip())
    held = [(p, [i for i in p.on(day) if during(i.starts_at, i.ends_at, window)]) for p in parties]
    busy = [(party, items) for party, items in held if items]
    if not busy:
        said = f"Yes, {who} are {'both' if len(parties) == 2 else 'all'} free on {DAYS[day]}{when}. {marks}"
        return Found(evidence, direct=said, settled=True, computed=True)
    lines = [f"No, not all of them are free on {DAYS[day]}{when}: {marks}", ""]
    for party, items in held:
        about = listed([f"{party.week.name(item)}, {span(item)}" for item in items]) if items else "free"
        lines.append(f"- **{party.name}**: {about}")
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


async def _on_one_day(
    db: AsyncSession,
    user: CurrentUser,
    parties: Sequence[Party],
    everyone: Week,
    day: int,
    window: tuple[time, time] | None,
    when: str,
    who: str,
    rooms: int,
) -> Found:
    free, pauses = gaps(everyone, day, window)
    evidence, marks = _cited(parties, [day], f"Free on {DAYS[day]}{when}")
    if not free and len(parties) == 1:
        text = f"{who} has no free slot on {DAYS[day]}{when}. {marks}"
        return Found(evidence, direct=text, settled=True, computed=True)
    if not free:
        lines = [f"{who} have no free slot together on {DAYS[day]}{when}. {marks}", ""]
        for party in parties:
            week = Week("", "", "", 0, everyone.document, party.week.classes)
            alone = "; ".join(map(str, gaps(week, day, window)[0])) or "no free slot"
            lines.append(f"- **{party.name}** alone: {alone}")
        return Found(evidence, direct="\n".join(lines), settled=True, computed=True)
    are = {1: "is", 2: "are both"}.get(len(parties), "are all")
    lines = [f"{who} {are} free on **{DAYS[day]}**{when} at: {marks}", ""]
    listing, source = [], None
    for gap in free:
        lines.append(f"- {gap}")
        starts, ends = time.fromisoformat(gap.starts), time.fromisoformat(gap.ends)
        empty, document = await room_service.empty_rooms(db, user, day, starts, ends, rooms)
        source = source or document
        if empty:
            places = "; ".join(f"{block} {', '.join(names)}" for block, names in sorted(empty.items()))
            listing.append(f"- {gap.starts} to {gap.ends}: {places}")
    if pauses:
        lines += ["", f"Breaks: {listed(pauses)}."]
    if listing and source:
        text = "\n".join(listing)
        evidence.append(evidence_from(source, 1, "Class timetable", f"Rooms without a class on {DAYS[day]}\n{text}"))
        lines += ["", f"Some rooms without a class for all of that time: [{len(evidence)}]", "", *listing]
        lines += ["", "This comes from the class timetables, so exams, events and other bookings are not in it."]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


# ---------------------------------------------------------------------------------------------------------------------
# The fullest day, and who has more classes


_MOST = re.compile(r"\b(?:more|most|max(?:imum)?|highest|greater|larger|largest|many more)\b")
_LEAST = re.compile(r"\b(?:less|lesser|least|fewer|fewest|min(?:imum)?|lowest|smaller|smallest)\b")
_FULL = re.compile(r"\b(?:bus(?:y|ier|iest)|heav(?:y|ier|iest)|hectic|packed|crowded|long(?:er|est)|full(?:er|est)?)\b")
_LIGHT = re.compile(
    r"\b(?:light(?:er|est)?|eas(?:y|ier|iest)|relax(?:ed|ing)|short(?:er|est)|empt(?:y|ier|iest)|chill|free(?:r|st))\b"
)
_ASKS_DAY = re.compile(
    rf"\b(?:which|what)(?: all)?(?: week)? ?days?\b|\bon which\b|\bday\b|{_WEEKDAY}.*\b(?:or|than|and|vs)\b.*{_WEEKDAY}"
)
_ENDS = re.compile(r"\b(?:ends?|finish(?:es)?|over|leave|go home|done|complete)\b")
_STARTS = re.compile(r"\b(?:starts?|begins?|come)\b")
_EARLY = re.compile(r"\b(?:early|earlier|earliest|first|soon(?:er|est)?)\b")
_LATE = re.compile(r"\b(?:late|later|latest|last)\b")
_LOAD_WORDS = set(
    """which what who when is am are be do does did have has having had the a an any all of for in on to and or than
    vs versus day days weekday weekdays class classes hour hours period periods lab labs lecture lectures session
    sessions slot slots free time timetable schedule more most maximum max highest greater larger largest many
    number count total less lesser least fewer fewest minimum min lowest smaller smallest busy busier busiest
    heavy heavier heaviest hectic packed crowded long longer longest full fuller fullest light lighter lightest
    easy easier easiest relaxed relaxing short shorter shortest empty emptier emptiest chill freer freest end ends
    finish finishes over leave go home done complete start starts begin begins come early earlier earliest first
    soon sooner soonest late later latest last after before lunch no not how much our there college with at get
    gets got compare comparison between same equal whose section sections that this my i we each per every tell
    show me please give among our year semester sem""".split()
)
_WHICH_SECTION = re.compile(r"\b(?:which|what|whose) (?:sections?|secs?|class(?:es)? (?=has|have|is|are|got|gets))")


async def _loads(db: AsyncSession, user: CurrentUser, text: str, now: datetime) -> Found | None:
    """ "Which day has more classes, monday or tuesday", "busiest day" and "which day am i free after lunch"."""
    more, less = _MOST.search(text) or _FULL.search(text), _LEAST.search(text) or _LIGHT.search(text)
    half = re.search(r"\b(?:after|before) lunch\b|\b(?:morning|afternoon|evening)s?\b", text) or re.search(
        rf"\b(?:after|before) {CLOCK}", text
    )
    edges = (_ENDS.search(text) or _STARTS.search(text)) and (_EARLY.search(text) or _LATE.search(text))
    if not (more or less or edges or (half and _FREE.search(text))) or re.search(r"\belectives?\b|\bcredits?\b", text):
        return None
    if _ENDS.search(text) and _STARTS.search(text) and _EARLY.search(text) and _LATE.search(text):
        return None  # "Which day do i start late and which day do i end early" are two questions.
    if not re.search(rf"\b(?:class|hour|period|lab|lecture|slot|day|time ?table|free|{_WEEKDAY})", text):
        return None
    cast = await cast_of(db, user, text, first_person=False)
    if _left(cast.text, _LOAD_WORDS):
        return None
    wanted = when_of(text, now)
    if _WHICH_SECTION.search(text) and (more or less):
        sections = await _all_sections(db, user, cast, text, now.date())
        return _by_party(sections, days_of(wanted), text) if len(sections) > 1 else None
    several = len(cast) > 1 or (len(cast) == 1 and re.search(r"\b(?:we|us|our|my|i)\b", text) and "than" in text)
    if not several and not _ASKS_DAY.search(text):
        return None
    if len(cast) == 1 and several:
        cast.own = True
    if not len(cast):
        cast.own = True
    if cast.own and not (user.department_code and user.batch_year and user.section):
        return None
    parties = await parties_of(db, user, cast, now.date())
    if isinstance(parties, Found):
        return parties
    if several:
        return _by_party(parties, days_of(wanted), text) if more or less else None
    days = days_of(wanted) if len(wanted.weekdays) > 1 else []
    return _by_day(parties[0], text, days, wanted, bool(less) and not more)


async def _all_sections(db: AsyncSession, user: CurrentUser, cast: Cast, text: str, today: date) -> list[Party]:
    """Every section of a programme in one semester, the reader's own unless another is named."""
    named = cast.classes[0] if cast.classes else Lookup(tool="timetable")
    semester = named.semester or semester_in(text)
    if semester is None and user.batch_year:
        semester = lookup_service.current_semester(user.batch_year, today)
    wanted = named.model_copy(update={"semester": semester, "section": None, "all_sections": True})
    weeks, problem = await class_of(db, user, wanted, today)
    if problem:
        return []
    return [Party(f"{programme_name(week.degree, week.code)} {week.section}", week) for week in weeks]


def _slots_of(party: Party, day: int, labs: bool = False) -> int:
    """How many slots of the day have a class."""
    held = [item for item in party.on(day) if item.is_lab or not labs]
    windows = [
        (time.fromisoformat(s["starts"]), time.fromisoformat(s["ends"])) for s in party.week.slots if s["number"]
    ]
    return sum(any(during(item.starts_at, item.ends_at, window) for item in held) for window in windows)


def _plural(count: int, name: str) -> str:
    return f"{count} {name}" if count == 1 else f"{count} {name}{'es' if name.endswith('s') else 's'}"


def _by_party(parties: Sequence[Party], days: list[int], text: str) -> Found:
    """Who has more classes, or more free time, on a day or in the week."""
    more, labs = bool(_MOST.search(text) or _FULL.search(text)), "lab" in text
    free = _FREE.search(text) is not None
    most = more != free  # The most free time is the fewest classes.
    shown = days or sorted({item.weekday for party in parties for item in party.week.classes})
    kind = "lab" if labs else "class"
    counts = {p.name: sum(len([i for i in p.on(day) if i.is_lab or not labs]) for day in shown) for p in parties}
    slots = {p.name: sum(_slots_of(p, day, labs) for day in shown) for p in parties}
    on = f" on {listed([DAYS[day] for day in days])}" if days else " a week"
    evidence, marks = _cited(parties, shown, f"{kind} count{on}")
    by_time = free or re.search(r"\b(?:hours?|slots?|time)\b", text) or _FULL.search(text) or _LIGHT.search(text)
    size = {name: (slots[name], counts[name]) if by_time else (counts[name], slots[name]) for name in counts}
    best_size = (max if most else min)(size.values())
    first = [name for name in size if size[name] == best_size]
    amount = f"{_plural(counts[first[0]], kind)} in {_plural(slots[first[0]], 'slot')}{on}"
    if len(first) == len(size):
        opening = f"{listed(first)} have the same: {amount}. {marks}"
    else:
        word = ("more" if most else "fewer") if len(size) == 2 else "the most" if most else "the fewest"
        word = {"fewer": "more free time", "the fewest": "the most free time"}.get(word, word) if free else word
        opening = f"**{listed(first)}** {'has' if len(first) == 1 else 'have'} {word}: {amount}. {marks}"
    rows = [[party.name, str(counts[party.name]), str(slots[party.name])] for party in parties]
    heads = ["Teacher" if parties[0].teacher else "Class", "Labs" if labs else "Classes", "Slots of 50 minutes"]
    return Found(evidence, direct="\n".join([opening, "", *table(heads, rows)]), settled=True, computed=True)


def _by_day(party: Party, text: str, days: list[int], wanted: Lookup, least: bool) -> Found | None:
    """The days of one class or teacher side by side."""
    shown = days or sorted({item.weekday for item in party.week.classes})
    labs = re.search(r"\blabs?\b", text) is not None
    held = {day: [item for item in party.on(day) if item.is_lab or not labs] for day in shown}
    slots = {day: _slots_of(party, day, labs) for day in shown}
    evidence, marks = _cited([party], shown, "Classes by day")
    who = f"**{party.name}**" if party.teacher else f"{party.name} (semester {party.week.semester})"
    rows = [
        [f"**{DAYS[d]}**", str(len(held[d])), str(slots[d]), f"{held[d][0].starts_at:%H:%M}" if held[d] else "\u2013",
         f"{max(item.ends_at for item in held[d]):%H:%M}" if held[d] else "\u2013"]
        for d in shown
    ]  # fmt: skip
    listing = table(["Day", "Labs" if labs else "Classes", "Slots", "First at", "Over at"], rows)
    lunch = _lunch([party])
    window: tuple[time, time] | None = None
    if (half := re.search(r"\b(after|before) lunch\b|\b(afternoon|evening|morning)s?\b", text)) and lunch:
        late = half[1] == "after" or half[2] in ("afternoon", "evening")
        window = (time.fromisoformat(lunch[1]), time(23, 59)) if late else (time(0, 0), time.fromisoformat(lunch[0]))
        when = "after lunch" if late else "before lunch"
    elif wanted.after or wanted.before:
        window, when = window_of(wanted, party.week.slots)[0], window_of(wanted, party.week.slots)[1].strip()
    if window and _FREE.search(text):
        free = [day for day in shown if not any(during(i.starts_at, i.ends_at, window) for i in held[day])]
        if free:
            opening = f"{who} has no class {when} on **{listed([DAYS[day] for day in free])}**. {marks}"
        else:
            opening = f"{who} has a class {when} on every day. {marks}"
        return Found(evidence, direct="\n".join([opening, "", *listing]), settled=True, computed=True)
    if (_ENDS.search(text) or _STARTS.search(text)) and not (_MOST.search(text) or _LEAST.search(text)):
        having = [day for day in shown if held[day]]
        ending = _ENDS.search(text) is not None
        clock = {d: max(i.ends_at for i in held[d]) if ending else held[d][0].starts_at for d in having}
        best = (max if _LATE.search(text) else min)(clock.values())
        named = listed([DAYS[day] for day in having if clock[day] == best])
        verb = "is over" if ending else "starts"
        edge = "latest" if _LATE.search(text) else "earliest"
        opening = f"{who} {verb} {edge} on **{named}**, at {best:%H:%M}. {marks}"
        return Found(evidence, direct="\n".join([opening, "", *listing]), settled=True, computed=True)
    # "Most free time" is the day with the fewest classes.
    turned = re.search(r"\b(?:free|empty) (?:time|slots?|periods?|hours?)\b|\bfree\b", text) and _MOST.search(text)
    least = least or bool(turned)
    if turned is None and re.search(r"\bfree\b", text) and _LEAST.search(text):
        least = False
    by_time = _FULL.search(text) or _LIGHT.search(text) or re.search(r"\bhours?\b|\bslots?\b|\btime\b|\bfree\b", text)
    size = {day: (slots[day], len(held[day])) if by_time else (len(held[day]), slots[day]) for day in shown}
    best_size = (min if least else max)(size.values())
    named_days = [day for day in shown if size[day] == best_size]
    if len(shown) > 2 and (_MOST.search(text) or _FULL.search(text)) and (_LEAST.search(text) or _LIGHT.search(text)):
        # "Which day has the most classes and which has the least".
        ends = []
        for pick, word in ((max, "fullest"), (min, "lightest")):
            picked = [day for day in shown if size[day] == pick(size.values())]
            amount = f"{_plural(len(held[picked[0]]), 'class')} in {_plural(slots[picked[0]], 'slot')}"
            ends.append(f"The {word} {'day' if len(picked) == 1 else 'days'} of {who}: "
                        f"**{listed([DAYS[day] for day in picked])}**, with {amount}. {marks}")  # fmt: skip
        return Found(evidence, direct="\n".join(["\n\n".join(ends), "", *listing]), settled=True, computed=True)
    if len(named_days) == len(shown):
        opening = f"{listed([DAYS[day] for day in shown])} are the same for {who}. {marks}"
        return Found(evidence, direct="\n".join([opening, "", *listing]), settled=True, computed=True)
    kind = "lab" if labs else "class"
    amount = f"{_plural(len(held[named_days[0]]), kind)} in {_plural(slots[named_days[0]], 'slot')}"
    if len(shown) == 2:
        other = next(day for day in shown if day not in named_days)
        against = f"{_plural(len(held[other]), kind)} in {_plural(slots[other], 'slot')} on {DAYS[other]}"
        word = "lighter" if least and by_time else "fuller" if by_time else "fewer" if least else "more"
        verb = "is" if by_time else "has"
        opening = f"**{DAYS[named_days[0]]}** {verb} {word} for {who}: {amount}, against {against}. {marks}"
    else:
        word = "lightest" if least else "fullest"
        verb = "day of" if len(named_days) == 1 else "days of"
        opening = f"The {word} {verb} {who}: **{listed([DAYS[day] for day in named_days])}**, with {amount}. {marks}"
    return Found(evidence, direct="\n".join([opening, "", *listing]), settled=True, computed=True)


# ---------------------------------------------------------------------------------------------------------------------
# Teachers of several classes, and the courses of one class with all that is known


_STAFF = r"(?:teachers?|facult(?:y|ies)|sirs?|mams?|madam|professors?|profs?|staffs?|lecturers?)"
_SAME = re.compile(rf"\bsame\b.*\b{_STAFF}\b|\b{_STAFF}\b.*\b(?:same|different)\b|\bdifferent {_STAFF}\b")
_JUDGED = r"(?:better|best|good|strict(?:er|est)?|lenient|nice(?:r|st)?|worse|worst|compar\w*|difference|vs|versus)"
_BETTER = re.compile(rf"\b{_JUDGED}\b.*\b{_STAFF}\b|\b{_STAFF}\b.*\b{_JUDGED}\b")
_SAME_WORDS = set(
    """do does did have has having is are the a an same different for of in on to and or as both all who which what
    teaches teach taught taking takes take handles handled handling by person one course subject class classes
    section sections with their there our teacher teachers faculty faculties sir sirs mam mams madam professor
    professors prof profs staff staffs lecturer lecturers also too other not each get got tell me please if
    whether theory lab better best good strict stricter strictest lenient nice nicer nicest worse worst compare
    compared comparison comparing difference differences vs versus between than more""".split()
)


async def _same_teacher(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Do cse b and cse e have the same teacher for os", and "who is the better os teacher in cse a or cse b"."""
    judged = _BETTER.search(text) is not None
    if not judged and not _SAME.search(text):
        return None
    cast = await cast_of(db, user, text)
    named = [word for word in " ".join(cast.of_course[:1]).split() if word not in _SAME_WORDS]
    cast.of_course = cast.of_course[1:]
    if len(cast.classes) + cast.own < 2 or cast.teachers or cast.of_course:
        return None
    parties = await parties_of(db, user, cast, today)
    if isinstance(parties, Found):
        return parties
    course = " ".join([*named, *_left(cast.text, _SAME_WORDS)])
    if len(parties) < 2 or (course and not any(party.week.matching(course) for party in parties)):
        return None
    evidence, _ = _cited(parties, range(7), "Teachers")
    # A class can have a second page with its staff, so the numbers don't run with the classes.
    first, number = 1, {}
    for party in parties:
        number[party.name], first = first, first + len(party.cite(range(7), "Teachers"))
    taught = [_taught(party.week, course) for party in parties]
    if course:
        lines, everyone = [], []
        name = next(iter(next(filter(None, taught))))
        for party, courses in zip(parties, taught, strict=True):
            who = next(iter(courses.values()), "") if courses else None
            everyone.append(_people(who or ""))
            said = f"**{who}**" if who else "not stated" if courses is not None and courses else "not in its timetable"
            lines.append(f"- {party.name}: {said} [{number[party.name]}]")
        same = bool(everyone[0]) and all(one == everyone[0] for one in everyone)
        opening = f"{'Yes' if same else 'No'}. {name} has {'the same teacher' if same else 'different teachers'}:"
        if not all(everyone):
            opening = f"The timetables don't name every teacher of {name}:"
        if judged:
            opening = f"{_UNRATED} Who teaches {name}:"
        return Found(evidence, direct="\n".join([opening, "", *lines]), settled=True, computed=True)
    names = list(dict.fromkeys(name for courses in taught for name in courses))
    rows, shared = [], []
    for name in names:
        whos = [courses.get(name, "\u2013") or "Not stated" for courses in taught]
        people = [_people(who) for who in whos]
        same = bool(people[0]) and all(one == people[0] for one in people)
        shared += [name] if same else []
        rows.append([f"**{name}**" if same else name, *whos])
    who = names_of(parties)
    opening = f"{who} share the teacher of {listed([f'**{name}**' for name in shared])}:" if shared else ""
    opening = opening or f"{who} have different teachers in every course:"
    opening = f"{_UNRATED} {opening}" if judged else opening
    heads = ["Course", *(f"{party.name} [{number[party.name]}]" for party in parties)]
    return Found(evidence, direct="\n".join([opening, "", *table(heads, rows)]), settled=True, computed=True)


_UNRATED = "Nobody rates teachers in my records, so I can't say who is better."


def _taught(week: Week, course: str) -> dict[str, str]:
    """Who teaches each course of a class, the lecture before its lab."""
    found: dict[str, str] = {}
    for item in sorted(week.matching(course) if course else week.classes, key=lambda item: item.is_lab):
        if item.course_code or course:
            name = re.split(r" \(Lab\)| \u2013 ", item.title)[0]
            found[name] = found.get(name) or (item.faculty or "")
    return found


def _people(value: str) -> frozenset[frozenset[str]]:
    return frozenset(words for _, words, _ in teacher_service.people_in(value))


_AT_ONCE = re.compile(
    r"\b(?:together|common|same (?:time|class|slot|hour|period|room)|combined|joint(?:ly)?|merged"
    r"|shar(?:e|es|ed|ing))\b"
)
_AT_ONCE_WORDS = set(
    """do does did is are there any a an the class classes together common same time times slot slots hour hours period
    periods room combined joint jointly merged share shares shared sharing have has having with and as for of in on to
    at we i which what when both or also held taken take attend sit theory lab labs day days lecture lectures session
    sessions our their between during all this that week who where list show me tell give""".split()
)


async def _classes_at_once(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Do we have free elective at the same time as cse a": the same course in the same slot, and in which rooms."""
    about_courses = re.search(rf"\b{_STAFF}\b|\b(?:subject|course)s?\b", text)
    if not _AT_ONCE.search(text) or _FREE.search(text) or about_courses:
        return None
    cast = await cast_of(db, user, text)
    if cast.teachers or cast.of_course:
        return None
    if not cast.own and cast.classes and all(one.section is None for one in cast.classes):
        return None  # "What is common between cse and ece" is about their courses.
    cast.own = cast.own or len(cast.classes) == 1
    course = " ".join(_left(cast.text, _AT_ONCE_WORDS))
    if len(cast) < 2 or (cast.own and not (user.department_code and user.batch_year and user.section)):
        return None
    parties = await parties_of(db, user, cast, today)
    if isinstance(parties, Found):
        return parties
    if len(parties) < 2 or (course and not any(party.week.matching(course) for party in parties)):
        return None
    wanted = days_of(settle(Lookup(tool="timetable"), text, today))
    held = []
    for party in parties:
        items = party.week.matching(course) if course else [item for item in party.week.classes if item.course_code]
        items = items if course or items else party.week.classes
        held.append({
            (item.weekday, item.starts_at, item.course_code or item.title.lower()): item
            for item in items if not wanted or item.weekday in wanted
        })  # fmt: skip
    keys = sorted(set(held[0]).intersection(*held[1:]))
    who, on = names_of(parties), f" on {listed([DAYS[day] for day in wanted])}" if wanted else ""
    evidence, marks = _cited(parties, wanted or range(7), "Classes at the same time")
    name = next((parties[0].week.name(item).split(" (Lab)")[0] for found in held for item in found.values()), course)
    if not keys:
        text = f"No, {who} have no {f'{name} class' if course else 'class of the same course'} at the same time{on}."
        lines = [f"{text} {marks}"]
        if course:
            lines.append("")
            for party, found in zip(parties, held, strict=True):
                times = listed([f"{DAYS[item.weekday]} {span(item)}" for item in found.values()])
                lines.append(f"- **{party.name}**: {times or 'not in its timetable'}")
        return Found(evidence, direct="\n".join(lines), settled=True, computed=True)
    rows, last = [], -1
    for key in keys:
        items = [found[key] for found in held]
        rooms = [item.room or "Not stated" for item in items]
        day = f"**{DAYS[key[0]]}**" if key[0] != last else ""
        rows.append([day, span(items[0]), parties[0].week.name(items[0]), *rooms])
        last = key[0]
    same_room = [row for row in rows if len({_room_name(room) for room in row[3:]}) == 1 and row[3] != "Not stated"]
    what = name if course else f"{_plural(len(keys), 'class')} of the same course"
    lines = [f"Yes, {who} have {what} at the same time{on}: {marks}", ""]
    lines += table(["Day", "Time", "Class", *(f"Room of {party.name}" for party in parties)], rows)
    if same_room:
        said = listed([f"{row[2]} at {row[1]}" for row in same_room[:4]])
        lines += ["", f"In the same room, so probably held together: {said}."]
    elif not any("Not stated" in row for row in rows):
        lines += ["", "None of them is in the same room, so each class has its own."]
    else:
        lines += ["", "The timetables don't state every room, so I can't tell which of them are held together."]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


def _room_name(room: str) -> str:
    return re.sub(r"[^a-z0-9]", "", room.lower())


_REACH = re.compile(
    r"\b(?:e-?mails?(?: (?:ids?|address(?:es)?))?|mails?(?: ids?)?|phones?(?: (?:numbers?|nos?))?|numbers?|intercoms?"
    r"|contacts?(?: (?:details?|numbers?|info(?:rmation)?))?|extensions?)\b"
)
_REACH_WORDS = set(
    """what which who are is the a of for my our all every each give show list tell get find me us i we can could you
    and with their them they please need want how to do reach call class section semester sem this names name details
    along both also plus have has it there any in by""".split()
)


async def _contacts(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Emails of my teachers": everyone who teaches the class, with what the lists say about them."""
    if not _REACH.search(text) or not re.search(r"\b(?:teachers|facult(?:y|ies)|professors|staffs?|lecturers)\b", text):
        return None
    cast = await cast_of(db, user, text)
    if len(cast.classes) > 1 or cast.teachers or cast.of_course or any(one.section is None for one in cast.classes):
        return None
    if _left(re.sub(rf"\b{_STAFF}\b|{_REACH.pattern}", " ", cast.text), _REACH_WORDS):
        return None
    if not cast.classes and not (user.department_code and user.batch_year and user.section):
        return None
    cast.own = not cast.classes
    parties = await parties_of(db, user, cast, today)
    if isinstance(parties, Found):
        return parties
    week = parties[0].week
    evidence = week.sources([], [f"Teachers of {week.who}", *map(week.line, week.classes)])
    taught: dict[str, list[str]] = {}
    for course, who in _taught(week, "").items():
        for name in filter(None, (one.strip() for one in who.split(","))):
            taught.setdefault(name, []).append(course)
    place: dict[tuple[Any, str], int] = {}

    def mark(document: Document, page: int, section: str, said: str) -> str:
        if (document.id, section) not in place:
            evidence.append(evidence_from(document, page, section, said))
            place[document.id, section] = len(evidence)
        elif said not in evidence[place[document.id, section] - 1].content:
            evidence[place[document.id, section] - 1].content += f"\n{said}"
        return f"[{place[document.id, section]}]"

    rows = []
    for name, courses in taught.items():
        known = await people_service.reached(db, user, name)
        mails = [f"{one} {mark(document, page, 'Class advisors', one)}" for one, document, page in known.mails]
        phones = [
            f"{people_service.number_on(one)} {mark(document, page, 'Intercom', one)}"
            for one, document, page in known.phones[:2]
        ]
        rows.append([f"**{name}**", listed(courses), "; ".join(mails) or "\u2013", "; ".join(phones) or "\u2013"])
    if not rows:
        return Found(missing=f"The timetable of {week.who} doesn't name its teachers", final=True)
    lines = [f"The teachers of {week.who}, with what the lists say about them: [1]", ""]
    lines += table(["Teacher", "Course", "E-mail", "Phone"], rows)
    lines += ["", "A dash means that neither the advisor list nor the campus intercom book has it."]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


_COURSES = re.compile(r"\b(?:subjects?|courses?|papers)\b")
_WANTS = (
    ("credits", re.compile(r"\bcredits?\b")),
    (
        "faculty",
        re.compile(rf"\b{_STAFF}\b|\bwho (?:all )?(?:teach(?:es)?|takes?|handles?)(?: (?:them|it|each|that))?\b"),
    ),
    ("room", re.compile(r"\b(?:class ?)?rooms?\b|\bvenues?\b|\bhalls?\b")),
    ("code", re.compile(r"\bcodes?\b")),
)
_COURSES_WORDS = set(
    """list show give tell get find what which are is all the a of for in on and with along their there this that
    these my our i we have has do does names name details detail table current now semester sem me please each
    every respective corresponding also both together plus subject subjects course courses who teaching taking by
    to it its them taken study studying wise""".split()
)


async def _courses_in_full(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "My subjects with credits and teachers": one table with what the curriculum and the timetable say."""
    if not _COURSES.search(text) or not re.search(r"\b(?:and|with|along|plus|n)\b|[,&+]", text):
        return None
    asked = [name for name, pattern in _WANTS if pattern.search(text)]
    if not {"faculty", "room"} & set(asked):
        return None
    cast = await cast_of(db, user, text, first_person=False)
    if len(cast.classes) > 1 or cast.teachers or cast.of_course:
        return None
    rest = cast.text
    for _, pattern in _WANTS:
        rest = pattern.sub(" ", rest)
    semester = re.search(_SEMESTER, rest)
    if _left(re.sub(_SEMESTER, " ", rest), _COURSES_WORDS):
        return None
    number = int(re.sub(r"\D", "", semester[0])) if semester else None
    if not cast.classes:
        if not (user.department_code and user.batch_year and user.section):
            return None
        own = lookup_service.current_semester(user.batch_year, today)
        if number not in (None, own):
            return await _of_another_semester(db, user, number or own, today)
        cast.own = True
    parties = await parties_of(db, user, cast, today)
    if isinstance(parties, Found):
        return parties
    week = parties[0].week
    # "23CSE214" is in one regulation only, so its row says how many credits it has.
    codes = {item.course_code for item in week.classes if item.course_code}
    known = await db.execute(
        select(CurriculumCourse, Document)
        .join(Document, Document.id == CurriculumCourse.document_id)
        .where(reader_scope(user), CurriculumCourse.course_code.in_(codes))
        .order_by(CurriculumCourse.department_code == week.code, CurriculumCourse.regulation_year)
    )
    printed = {course.course_code: (course, document) for course, document in known}
    evidence = week.sources(week.classes, [f"Courses of {week.who}", *map(week.line, week.classes)])
    marks = "".join(f"[{number}]" for number in range(1, len(evidence) + 1))
    pages: dict[tuple[Any, int], int] = {}
    rows, teachers = [], _taught(week, "")
    for name, who in teachers.items():
        held = [item for item in week.classes if re.split(r" \(Lab\)| \u2013 ", item.title)[0] == name]
        code = held[0].course_code or ""
        course, document = printed.get(code, (None, None))
        credits = f"{course.credits.normalize():f}" if course and course.credits is not None else "\u2013"
        if course and document:
            page = (document.id, course.source_page or 1)
            if page not in pages:
                line = f"{document.title or document.filename}, {course.regulation_year} regulation"
                evidence.append(evidence_from(document, page[1], "Course list", line))
                pages[page] = len(evidence)
            evidence[pages[page] - 1].content += f"\n{code} {course.course_name}: {credits} credits"
            credits += f" [{pages[page]}]"
        rooms = list(dict.fromkeys(item.room for item in held if item.room and not item.is_lab))
        row = [code or "\u2013", course.course_name if course else name, credits, who or "Not stated"]
        rows.append([*row, *([listed(rooms) if rooms else "Not stated"] if "room" in asked else [])])
    heads = ["Code", "Course", "Credits", "Faculty", *(["Room"] if "room" in asked else [])]
    text = "\n".join([f"The courses of {week.who}: {marks}", "", *table(heads, rows)])
    return Found(evidence, direct=text, settled=True, computed=True)


async def _of_another_semester(db: AsyncSession, user: CurrentUser, semester: int, today: date) -> Found | None:
    """Teachers are only known for the semester that is running."""
    found = await lookup_service.courses(db, user, Lookup(tool="courses", semester=semester), today)
    if not found.direct:
        return None
    note = f"Who teaches them isn't in my records, because your class has no timetable for semester {semester}."
    found.direct = f"{found.direct}\n\n{note}"
    found.settled = True
    return found


# ---------------------------------------------------------------------------------------------------------------------
# Timetables next to each other, and who has a course first


_NEXT_TO = re.compile(r"\b(?:compar\w*|differ\w*|vs|versus|side by side|next to each other)\b")
_WEEKS = re.compile(r"\b(?:time ?tables?|schedules?|class(?:es)?|lectures?|periods?)\b")
_AT_THE_MOMENT = re.compile(r"\b(?:now|currently|at the moment)\b")
_NEXT_TO_WORDS = set(
    """what which is are the a an of for in on and or with to between show give tell get find see put me our we both do
    does did have has having compare compared comparison comparing difference differences different differ vs versus
    side by next each other others one time timetable timetables table schedule schedules class classes lecture
    lectures period periods day week how about please can you doing currently at moment running going happening that
    this section sections any there all full whole regular""".split()
)
_DAY_NAMED = re.compile(rf"@ (?:(?:on|for|this|next|coming) )*({_WEEKDAY}|today|tomorrow|yesterday)\b")


async def _side_by_side(db: AsyncSession, user: CurrentUser, text: str, now: datetime) -> Found | None:
    """ "Compare cse a and cse b on monday" and "what are cse b and cse e doing now"."""
    at_once = _AT_THE_MOMENT.search(text) is not None
    if _FREE.search(text) or not (at_once or _NEXT_TO.search(text) or _WEEKS.search(text)):
        return None
    cast = await cast_of(db, user, text)
    if not 2 <= len(cast) <= 4 or cast.of_course or any(one.section is None for one in cast.classes):
        return None
    if len(set(_DAY_NAMED.findall(cast.text))) > 1 or _left(cast.text, _NEXT_TO_WORDS):
        return None  # "Cse a on monday and cse b on tuesday" are two questions.
    if cast.own and not (user.department_code and user.batch_year and user.section):
        return None
    parties = await parties_of(db, user, cast, now.date())
    if isinstance(parties, Found):
        return parties
    grid = next((party.week for party in parties if party.week.slots), None)
    if len(parties) < 2 or grid is None:
        return None
    wanted, special = await _on_that_day(db, user, text, when_of(text, now), now.date())
    found = _doing(parties, now) if at_once else _next_to(parties, grid, wanted)
    if special:
        found = calendar_service.add_to(found, *special, group=group_of(user.batch_year, now.date()))
    found.compared = True
    return found


def _cell(party: Party, items: Sequence[TimetableEntry], rooms: bool = True, timed: bool = False) -> str:
    said = []
    for item in items:
        name = party.week.name(item)
        if party.teacher:
            name = f"{item.title} ({item.department_code} {item.section} sem {item.semester})"
        name = f"{span(item)}: {name}" if timed else name
        said.append(f"{name}, {item.room}" if rooms and item.room else name)
    return "; ".join(dict.fromkeys(said))


def _doing(parties: Sequence[Party], now: datetime) -> Found:
    day, clock = (now.weekday() + 1) % 7, now.time()
    evidence, marks = _cited(parties, [day], f"Classes at {clock:%H:%M}")
    rows = []
    for party in parties:
        held = party.on(day)
        running = [item for item in held if item.starts_at <= clock < item.ends_at]
        later = [item for item in held if item.starts_at > clock][:1]
        after = _cell(party, later, timed=True) or "No more classes today"
        rows.append([f"**{party.name}**", _cell(party, running) or "Free", after])
    heads = ["Teacher" if parties[0].teacher else "Class", "Now", "Next"]
    lines = [f"On {DAYS[day]} at {clock:%H:%M}: {marks}", "", *table(heads, rows)]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


def _next_to(parties: Sequence[Party], grid: Week, wanted: Lookup) -> Found:
    """The slots of the day or the week with a column for each class. Slots in which all are free are left out."""
    window, when = window_of(wanted, grid.slots)
    days = days_of(wanted) or sorted({item.weekday for party in parties for item in party.week.classes})
    evidence, marks = _cited(parties, days, f"Next to each other{when}")
    one_day = len(days) == 1
    rows: list[list[str]] = []
    shared: list[str] = []
    for day in days:
        held: list[tuple[str, str, list[str]]] = []
        for slot in grid.slots:
            starts, ends = time.fromisoformat(slot["starts"]), time.fromisoformat(slot["ends"])
            if window and not during(starts, ends, window):
                continue
            items = [[i for i in party.on(day) if i.starts_at < ends and starts < i.ends_at] for party in parties]
            cells = [_cell(party, own, one_day) for party, own in zip(parties, items, strict=True)]
            if not any(cells):
                continue
            codes = [{item.course_code or item.title.lower() for item in own} for own in items]
            if all(codes) and set.intersection(*codes):
                name = re.split(r" \(Lab\)| \u2013 ", items[0][0].title)[0]
                shared.append(f"{name} at {slot['starts']}" + ("" if one_day else f" on {DAYS[day]}"))
            if held and held[-1][1] == slot["starts"] and held[-1][2] == cells:
                held[-1] = (held[-1][0], slot["ends"], cells)
            else:
                held.append((slot["starts"], slot["ends"], cells))
        for place, (first, last, cells) in enumerate(held):
            label = [] if one_day else [f"**{DAYS[day]}**" if place == 0 else ""]
            rows.append([*label, f"{first} to {last}", *(cell or "\u2013" for cell in cells)])
    on = f" on **{listed([DAYS[day] for day in days])}**" if wanted.weekdays else " in the regular week"
    who = names_of(parties)
    if not rows:
        return Found(evidence, direct=f"{who} have no classes{on}{when}. {marks}", settled=True, computed=True)
    lines = [f"{who} side by side{on}{when}: {marks}", ""]
    lines += table([*([] if one_day else ["Day"]), "Time", *(party.name for party in parties)], rows)
    all_of_them = "Both" if len(parties) == 2 else "All of them"
    if shared:
        lines += ["", f"{all_of_them} have the same course at the same time: {listed(shared)}."]
    if one_day:
        everyone = Week("", "", "", 0, grid.document, [item for party in parties for item in party.week.classes])
        free = "; ".join(map(str, gaps(everyone, days[0], window)[0]))
        lines += ["", f"{all_of_them} are free at: {free}." if free else "They have no free slot together."]
    else:
        lines += ["", "Name a day, and I show the rooms as well."]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


_FIRST = re.compile(r"\b(?:before|after|earlier|first|later)\b")
_FIRST_WORDS = set(
    """does do did is are has have having get gets got which what who whose when section sections class classes the a an
    on in at of for or and than before after earlier first later time their its it this that starts start comes come
    with period today to be will""".split()
)


async def _who_first(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Does cse a have os before cse b on friday"."""
    if not _FIRST.search(_WHEN.sub(" ", text)) or _FREE.search(text):
        return None
    cast = await cast_of(db, user, text)
    if len(cast.classes) + cast.own != 2 or cast.teachers or any(one.section is None for one in cast.classes):
        return None
    course = " ".join([*cast.of_course[:1], *_left(cast.text, _FIRST_WORDS)])
    cast.of_course = []
    if not course or (cast.own and not (user.department_code and user.batch_year and user.section)):
        return None
    parties = await parties_of(db, user, cast, today)
    if isinstance(parties, Found):
        return parties
    if len(parties) != 2 or not all(party.week.matching(course) for party in parties):
        return None
    days = days_of(settle(Lookup(tool="timetable"), text, today))
    held = [[i for i in party.week.matching(course) if not days or i.weekday in days] for party in parties]
    name = re.split(r" \(Lab\)| \u2013 ", parties[0].week.matching(course)[0].title)[0]
    shown = days or sorted({item.weekday for items in held for item in items})
    evidence, marks = _cited(parties, shown, f"{name}: who has it first")
    rows, first_by_day = [], {}
    for day in shown:
        own = [sorted((i for i in items if i.weekday == day), key=lambda i: i.starts_at) for items in held]
        cells = ["; ".join(span(item) + (" (lab)" if item.is_lab else "") for item in items) for items in own]
        first = ""
        if all(own):
            starts = [items[0].starts_at for items in own]
            first = "Same time" if starts[0] == starts[1] else parties[starts.index(min(starts))].name
        first_by_day[day] = first
        rows.append([f"**{DAYS[day]}**", *(cell or "\u2013" for cell in cells), first or "\u2013"])
    if len(shown) == 1:
        first, on = first_by_day[shown[0]], f" on {DAYS[shown[0]]}"
        if first == "Same time":
            opening = f"{names_of(parties)} have {name} at the same time{on}. {marks}"
        elif first:
            asks = re.match(r"(?:do|does|is|are|will) ", text)
            wants = parties[1 if re.search(r"\b(?:after|later)\b", text) else 0].name
            answer = ("Yes. " if first == wants else "No. ") if asks else ""
            opening = f"{answer}**{first}** has {name} first{on}. {marks}"
        else:
            without = [party.name for party, items in zip(parties, held, strict=True) if not items]
            opening = f"{listed(without)} {'has' if len(without) == 1 else 'have'} no {name}{on}. {marks}"
    else:
        opening = f"When {names_of(parties)} have {name}, and who has it first: {marks}"
    lines = [opening, "", *table(["Day", *(party.name for party in parties), "First"], rows)]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True, compared=True)


# ---------------------------------------------------------------------------------------------------------------------
# When the advisors of a class are free


_ADVISORS = re.compile(
    r"\b(?:(?:my|our|the) )?(?:class |faculty |batch )?(?:advis[eo]rs?|counsell?ors?|mentors?)(?:'s?)?(?!\w)"
    r"|\b(?:my|our) class (?:teachers?|sirs?|mams?)(?:'s?)?(?!\w)"
)
_REACHABLE = re.compile(r"\b(?:free|busy|available|availability|where|meet|see|catch|find|reach|class(?:es)?|now)\b")
_ADVISOR_WORDS = set(
    """is are am when where what which who at time times can could will would i we meet find catch see reach free
    available availability busy now right currently and or they them their he she him her class classes have has having
    do does a an the in on for of tell me please hours hour slot slots timetable schedule be get to talk today any
    both""".split()
)


async def _advisors_free(db: AsyncSession, user: CurrentUser, text: str, now: datetime) -> Found | None:
    """ "Is my class advisor free now, and where are they". A class has two of them, and their classes are elsewhere."""
    rest = _ADVISORS.sub(" ", text)
    if rest == text or not _REACHABLE.search(rest):
        return None
    cast = await cast_of(db, user, rest, first_person=False)
    if len(cast) > 1 or cast.teachers or cast.of_course or _left(cast.text, _ADVISOR_WORDS):
        return None
    if not cast.classes and not (user.department_code and user.batch_year and user.section):
        return None
    cast.own = not cast.classes
    parties = await parties_of(db, user, cast, now.date())
    if isinstance(parties, Found):
        return parties
    week = parties[0].week
    named = (week.details.get("advisors") or {}).get("names") or []
    started = now.year if now.month >= 6 else now.year - 1
    batch, pg = started - (week.semester - 1) // 2, week.degree != "BTech"
    listing = await advisor_service.of_class(db, user, week.code, week.section, batch, pg, named)
    if listing is None or not listing.direct:
        return None
    # The sentence names them in bold, and the coordinators of the batch after it.
    names = re.findall(r"\*\*([^*]+)\*\*", listing.direct.split(" Batch coordinator")[0])
    known = await teacher_service.everyone(db, user)
    evidence, lines = list(listing.evidence), []
    wanted, special = await _on_that_day(db, user, text, when_of(text, now), now.date())
    at_once = _AT_THE_MOMENT.search(text) or not (wanted.weekdays or re.search(r"\bwhen\b|\btime\b", text))
    if at_once:
        wanted = wanted.model_copy(update={"weekdays": [f"{now:%A}".lower()], "at": f"{now:%H:%M}"})
    for name in names:
        person = _person_called(name, known)
        if person is None:
            lines += ["", f"**{name}** isn't in the class timetables I have, so I can't tell when they are free."]
            continue
        found = await teacher_service.hours(db, user, wanted.model_copy(update={"teacher": person.name, "free": True}))
        lines += ["", shifted((found.direct or "").replace(f"\n\n{teacher_service.NOTE}", ""), len(evidence))]
        evidence += found.evidence
    said = f"The advisors of {week.who} are {listed([f'**{name}**' for name in names])}. [1]"
    if len(names) == 1:
        said = f"The advisor of {week.who} is **{names[0]}**. [1]"
    lines = [said, *lines, "", f"{teacher_service.NOTE} It doesn't tell where they are between their classes."]
    answer = Found(evidence, direct="\n".join(lines), settled=True, computed=True, compared=True)
    return calendar_service.add_to(answer, *special) if special and special[1].is_off(special[0]) else answer


def _person_called(name: str, known: Sequence[teacher_service.Person]) -> teacher_service.Person | None:
    """The advisor list prints "Dr. M Ashalatha" and the timetables "Dr. Ashalatha. M"."""
    named = teacher_service.people_in(name)
    if not named:
        return None
    _, words, initials = named[0]
    if same := [one for one in known if one.words == words]:
        letters = set("".join(initials))
        return next((one for one in same if set("".join(one.initials)) == letters), same[0])
    # "Asha Rao" can be printed as "Rao A", but not with another title.
    title = re.match(r"(?i)\W*(dr|prof|mr|mrs|ms)\b", name)
    for one in known:
        shared, more = words & one.words, (words ^ one.words)
        letters = set("".join(initials | one.initials))
        alike = title is None or re.match(rf"(?i)\W*{title[1]}\b", one.name)
        if shared and alike and all(word[0] in letters for word in more):
            return one
    return None


async def _course_loads(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Which has more classes, os or daa", counted in the regular week of the reader's class."""
    if not (_MOST.search(text) or _LEAST.search(text) or re.search(r"\b(?:same|equal|compare)\b", text)):
        return None
    if not re.search(r"\b(?:class(?:es)?|hours?|periods?|lectures?|labs?|slots?)\b", text):
        return None
    if not (user.department_code and user.batch_year and user.section):
        return None
    pieces = re.split(r"\s*,\s*|\s+(?:and|or|vs\.?|versus|than|with)\s+", re.sub(r"[?!]", " ", text))
    named = [" ".join(_left(piece, _LOAD_WORDS | {"course", "courses", "subject", "subjects"})) for piece in pieces]
    named = list(dict.fromkeys(filter(None, named)))
    if not 2 <= len(named) <= 4:
        return None
    weeks, problem = await class_of(db, user, Lookup(tool="timetable"), today)
    if problem or len(weeks) != 1:
        return None
    week = weeks[0]
    held = {name: week.matching(name) for name in named}
    if not all(held.values()) or len({week.name(items[0]) for items in held.values()}) != len(held):
        return None
    windows = [(time.fromisoformat(s["starts"]), time.fromisoformat(s["ends"])) for s in week.slots if s["number"]]
    rows, sizes = [], {}
    for items in held.values():
        slots = sum(sum(during(item.starts_at, item.ends_at, one) for one in windows) for item in items)
        name = min((week.name(item) for item in items if not item.is_lab), key=len, default=week.name(items[0]))
        labs = sum(item.is_lab for item in items)
        sizes[name] = (len(items), slots) if not re.search(r"\b(?:hours?|slots?)\b", text) else (slots, len(items))
        rows.append([name, str(len(items) - labs), str(labs), str(slots)])
    most = _LEAST.search(text) is None
    best_size = (max if most else min)(sizes.values())
    first = [name for name, size in sizes.items() if size == best_size]
    word = ("more" if most else "fewer") if len(sizes) == 2 else "the most" if most else "the fewest"
    same = f"{listed(list(sizes))} have equally many classes in the week of"
    opening = same if len(first) > 1 else f"**{first[0]}** has {word} classes in the week of"
    shown = [item for items in held.values() for item in items]
    evidence = week.sources(shown, [week.line(item) for item in shown])
    who = f"{programme_name(week.degree, week.code)} {week.section}"
    lines = [f"{opening} {who}: [1]", "", *table(["Course", "Lectures", "Labs", "Slots of 50 minutes"], rows)]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True)


async def asked_about(db: AsyncSession, user: CurrentUser, text: str, now: datetime) -> Found | None:
    return (
        await _free_together(db, user, text, now)
        or await _advisors_free(db, user, text, now)
        or await _same_teacher(db, user, text, now.date())
        or await _contacts(db, user, text, now.date())
        or await _classes_at_once(db, user, text, now.date())
        or await _who_first(db, user, text, now.date())
        or await _side_by_side(db, user, text, now)
        or await _loads(db, user, text, now)
        or await _course_loads(db, user, text, now.date())
        or await _courses_in_full(db, user, text, now.date())
    )
