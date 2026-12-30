"""What is held in a room, and when no class is, from the timetables of every class."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, TimetableEntry
from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services.lookup_service import DAYS, Found, evidence_from, listed
from app.services.rbac import reader_scope
from app.services.search_service import Evidence
from app.services.timetable_service import (
    Week,
    days_of,
    during,
    free_periods,
    settle,
    span,
    table,
    window_of,
)

NOTE = "This comes from the class timetables, so exams, events and other bookings are not in it."
_CODE = re.compile(r"\b([A-Z])[ -]?(\d{3})\b")
_BLOCK = re.compile(r"\bAB[ -]*(I{1,3}|IV|[1-4])\b")
_ROMAN = {"I": "1", "II": "2", "III": "3", "IV": "4"}
_NAMED = {  # The names of rooms without a number, as students and the timetables write them.
    "Achala": r"achala",
    "PG Lab": r"pg[ -]*lab",
    "HW Lab": r"(?:hw|hardware)[ -]*lab",
    "CP Lab 1": r"cp[ -]*lab[ -]*(?:1|i)\b",
    "CP Lab 2": r"cp[ -]*lab[ -]*(?:2|ii)\b",
}
_ASKED = {**_NAMED, "CP Lab": r"cp[ -]*lab|programming lab"}
_ANY = re.compile(
    r"^(?:is )?(?:any |a |some )?(?:class ?|lecture )?rooms? (?:is |are |that are |thats )?"
    r"(?:free|empty|vacant|available)\b"
    r"|\b(?:which|what|any|list|empty|free) (?:all )?(?:the )?(?:free |empty )?(?:class ?|lecture )?(?:rooms?|halls?)\b"
)
_CUE = re.compile(
    r"\b(?:free|empty|vacant|available|occupied|busy|used|held|class(?:es)?|time ?table|schedule|now|who|which|what"
    r"|today|tomorrow|slots?)\b"
)
# The labs that no timetable prints a number for, and what every lab is called.
_ANY_LAB = re.compile(
    r"\b(?:which|what|any|list|empty|free) (?:all )?(?:the )?(?:free |empty )?(?:computer |cp |programming )?labs?\b"
    r"|\blabs? (?:is|are) (?:free|empty|available)\b"
)
_NOT_THIS = re.compile(r"\b(?:where|how|way|route|reach|go to|floor|block|near|direction\w*|location|exams?|book\w*)\b")
_FREE = re.compile(r"\b(?:free|empty|vacant|available)\b")
_NOW = re.compile(r"\b(?:right now|now|currently|at the moment)\b")
Held = tuple[TimetableEntry, Document]


@dataclass
class Room:
    name: str
    classes: list[Held] = field(default_factory=list)


def _block(text: str) -> str:
    found = _BLOCK.search(text)
    return f"AB{_ROMAN.get(found[1], found[1])}" if found else ""


def rooms_in(item: TimetableEntry) -> set[tuple[str, str]]:
    """The (block, room) pairs of a class. Some timetables print the room behind the title."""
    printed = (item.room or item.title).upper()
    places = {(_block(printed), f"{letter}{number}") for letter, number in _CODE.findall(printed)}
    return places | {(_block(printed), name) for name, spelled in _NAMED.items() if re.search(spelled, printed.lower())}


def named_in(message: str) -> tuple[str, str] | None:
    """ "Is A 103 free" and "ab3 cp lab 2" as (block, room)."""
    text = message.upper()
    block = _block(text)
    if found := _CODE.search(_BLOCK.sub(" ", text)):
        return block, f"{found[1]}{found[2]}"
    name = next((name for name, spelled in _ASKED.items() if re.search(rf"\b(?:{spelled})", message.lower())), None)
    return (block, name) if name else None


_SPELLED_BLOCK = re.compile(r"\b(?:academic )?block[ -]*(iii|ii|i|[1-3])\b")


def blocks_in(text: str) -> list[str]:
    """ "Ab2 and academic block 3" as ["AB2", "AB3"]."""
    return [f"AB{_ROMAN.get(one, one)}" for one in dict.fromkeys(_BLOCK.findall(text.upper()))]


async def asked_about(db: AsyncSession, user: CurrentUser, message: str, now: datetime) -> Found | None:
    text = _SPELLED_BLOCK.sub(r"ab\1", " ".join(message.lower().split()))
    if (
        re.match(r"(?:where(?: is| are|'s)?|location of|which (?:floor|block|building) is)\b", text)
        and len(text.split()) <= 9
    ):
        return await _where(db, user, text)
    labs = _ANY_LAB.search(text) is not None and _FREE.search(text) is not None
    asked, any_room = named_in(text), labs or (_ANY.search(text) is not None and _FREE.search(text) is not None)
    if not (asked or any_room) or not _CUE.search(text) or _NOT_THIS.search(text) or len(text.split()) > 14:
        return None
    wanted = settle(Lookup(tool="timetable"), text, now.date()).model_copy(update={"all_sections": False})
    timed = wanted.slot or wanted.at or wanted.after or wanted.before
    if re.search(r"\b(?:afternoon|evening)\b", text) and not timed:
        wanted = wanted.model_copy(update={"after": "13:00"})
    elif re.search(r"\bmorning\b", text) and not timed:
        wanted = wanted.model_copy(update={"before": "13:00"})
    elif _NOW.search(text) or (not wanted.weekdays and not timed and _FREE.search(text)):
        wanted = wanted.model_copy(update={"at": f"{now:%H:%M}"})
    if not wanted.weekdays and (wanted.at or wanted.slot or wanted.after or wanted.before):
        wanted = wanted.model_copy(update={"weekdays": [f"{now:%A}".lower()]})
    rooms = await every_room(db, user)
    if asked is None:
        return _free_rooms(rooms, wanted, blocks_in(text), labs)
    block, name = asked
    fitting = {
        key: room
        for key, room in rooms.items()
        if (key[1] == name or (name == "CP Lab" and key[1].startswith(name))) and (not block or key[0] in (block, ""))
    }
    if not fitting:
        return None
    return _room(name, fitting, wanted, _FREE.search(text) is not None)


async def every_room(db: AsyncSession, user: CurrentUser) -> dict[tuple[str, str], Room]:
    """The rooms that the timetables name, with their classes. They are read once in a request."""
    if (known := db.info.get(("rooms", user.id))) is None:
        entry = TimetableEntry
        rows = await db.execute(
            select(entry, Document)
            .join(Document, Document.id == entry.document_id)
            .where(reader_scope(user))
            .order_by(entry.weekday, entry.starts_at, entry.department_code, entry.semester, entry.section)
        )
        known = db.info["rooms", user.id] = {}
        for item, document in rows:
            for block, name in rooms_in(item):
                room = known.setdefault((block, name), Room(f"{name} ({block})" if block else name))
                room.classes.append((item, document))
    return cast(dict[tuple[str, str], Room], known)


async def empty_rooms(
    db: AsyncSession, user: CurrentUser, day: int, starts: time, ends: time, most: int = 2
) -> tuple[dict[str, list[str]], Document | None]:
    """Class rooms without a class for all of that time, a few of each block, and a timetable to cite."""
    free: dict[str, list[str]] = {}
    document = None
    for (block, name), room in sorted((await every_room(db, user)).items()):
        taken = any(i.weekday == day and i.starts_at < ends and starts < i.ends_at for i, _ in room.classes)
        # A lab is not a place to sit together, and a room of one odd line may be misread.
        if block and not taken and re.fullmatch(r"[A-Z]\d{3}", name) and len(room.classes) > 1:
            document = document or room.classes[0][1]
            if len(free.setdefault(block, [])) < most:
                free[block].append(name)
    return free, document


_FLOORS = {"GF": "ground floor", "FF": "first floor", "SF": "second floor", "TF": "third floor"}


async def _where(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Where is CP Lab 2": a lab without a number, as the class timetables print its place."""
    asked = named_in(text)
    if asked is None or asked[1] not in _ASKED:
        return None
    rows = await db.execute(
        select(TimetableEntry, Document)
        .join(Document, Document.id == TimetableEntry.document_id)
        .where(reader_scope(user), TimetableEntry.room.is_not(None))
    )
    places: dict[tuple[str, str], tuple[set[str], set[str], Held, str]] = {}
    for item, document in rows:
        for block, name in rooms_in(item):
            if not block or not name.startswith(asked[1]) or (asked[0] and asked[0] != block):
                continue
            printed = str(item.room)
            floors, codes, _, _ = places.setdefault((block, name), (set(), set(), (item, document), printed))
            floors |= {_FLOORS[short] for short in re.findall(r"\b(GF|FF|SF|TF)\b", printed.upper())}
            codes |= {f"{letter}-{number}" for letter, number in _CODE.findall(printed.upper())}
    if not places:
        return None
    evidence, lines = [], []
    for (block, name), (floors, codes, (item, document), printed) in sorted(places.items()):
        evidence.append(evidence_from(document, item.details_page, "Timetable", f"{item.title}: {printed}"))
        parts = [block, *(["/".join(sorted(floors))] if floors else [])]
        parts += [f"room {' or '.join(sorted(codes))}"] if codes else []
        lines.append(f"**{name}**: {', '.join(parts)} [{len(evidence)}]")
    if len(lines) == 1:
        return Found(evidence, direct=f"{lines[0].replace('**: ', '** is in ', 1)}", computed=True)
    head = f"The class timetables print {asked[1]} in {len(lines)} places, so look at the one your class has:"
    return Found(evidence, direct="\n".join([head, "", *(f"- {line}" for line in lines)]), computed=True)


def _slots(rooms: dict[tuple[str, str], Room]) -> list[dict[str, object]]:
    details = (doc.metadata_json.get("extraction") or {} for room in rooms.values() for _, doc in room.classes)
    return max((item.get("slots") or [] for item in details), key=len, default=[])


def _line(item: TimetableEntry) -> str:
    who = f"{item.department_code} {item.section} semester {item.semester}"
    return f"{DAYS[item.weekday]} {span(item)}: {who}, {item.title}, room {item.room or 'in the title'}"


def _sources(classes: list[Held], said: list[str]) -> tuple[list[Evidence], dict[UUID, int]]:
    documents = {document.id: document for _, document in classes}
    number = {document_id: place for place, document_id in enumerate(documents, 1)}
    evidence = []
    for document_id, document in documents.items():
        own = [_line(item) for item, one in classes if one.id == document_id]
        evidence.append(evidence_from(document, 1, "Class timetable", "\n".join([*said, *own])))
    return evidence, number


def _room(name: str, rooms: dict[tuple[str, str], Room], wanted: Lookup, free: bool) -> Found:
    slots = _slots(rooms)
    window, when = window_of(wanted, slots)
    if wanted.slot is not None and window is None:
        return Found(missing=f"The timetables have no slot {wanted.slot}", final=True)
    days = days_of(wanted)
    on = f" on {listed([DAYS[day] for day in days])}" if days else ""
    held = {(item.id): (item, document) for room in rooms.values() for item, document in room.classes}
    of_days = [one for one in held.values() if not days or one[0].weekday in days]
    then = [one for one in of_days if during(one[0].starts_at, one[0].ends_at, window)]
    shown = (then if window else of_days)[:40]
    names = sorted(room.name for room in rooms.values())
    # Some timetables print no block, so "A103" is the one of the block that others print.
    shown_names = [one for one in names if not any(other.startswith(f"{one} (") for other in names)]
    called = listed(shown_names, "or")
    # Every timetable was read for "no class is held", and the ones that use the room are shown for it.
    evidence, number = _sources(shown or of_days[:3] or list(held.values())[:3], [f"{called}{on}{when}"])
    marks = "".join(f"[{place}]" for place in list(number.values())[:4])

    def rows(classes: list[Held]) -> list[str]:
        together: dict[tuple[object, ...], list[Held]] = {}
        for item, document in classes:
            together.setdefault(
                (item.weekday, item.starts_at, item.ends_at, item.course_code or item.title), []
            ).append((item, document))
        lines = []
        for group in together.values():
            item = group[0][0]
            who = ", ".join(f"{i.department_code} {i.section} sem {i.semester} [{number[d.id]}]" for i, d in group)
            day = [] if len(days) == 1 else [DAYS[item.weekday]]
            lines.append([*day, span(item), re.split(r" \u2013 ", item.title)[0], who, item.room or ""])
        return table([*([] if len(days) == 1 else ["Day"]), "Time", "Class", "For", "Room"], lines)

    if window and not then:
        lines = [f"No class is in {called}{on}{when}. {marks}"]
        later = [one for one in of_days if one[0].starts_at >= window[0]]
        if later and wanted.at:
            item, document = later[0]
            source = f" [{number[document.id]}]" if document.id in number else ""
            lines.append(f"The next one that day starts at {item.starts_at:%H:%M}.{source}")
    elif window:
        taken = {item.id for item, _ in then}
        busy = {room.name for room in rooms.values() if any(item.id in taken for item, _ in room.classes)}
        empty = [one for one in shown_names if one not in busy]
        lines = [f"{called} {'is not free' if free else 'has a class'}{on}{when}:", "", *rows(shown)]
        if empty and busy <= set(shown_names):
            # "Is cp lab free" where two rooms have that name.
            are, others = "is" if len(empty) == 1 else "are", listed(sorted(busy))
            lines[0] = f"{listed(empty)} {are} free{on}{when}. {others} {'has' if len(busy) == 1 else 'have'} a class:"
    elif free and days and slots:
        week = Week("", "", "", 0, of_days[0][1] if of_days else next(iter(held.values()))[1], [i for i, _ in of_days])
        lines = [f"No class is in {called} at these times: {marks}", ""]
        for day in days:
            week.classes = [item for item, _ in of_days if item.weekday == day] or week.classes[:0]
            lines.append(f"- **{DAYS[day]}**: {'; '.join(free_periods(week, day, None)[0]) or 'none'}")
        if of_days:
            lines += ["", f"The classes{on}:", "", *rows(shown)]
    elif not shown:
        lines = [f"No class is in {called}{on}. {marks}"]
    else:
        lines = [f"The classes in {called}{on}:", "", *rows(shown)]
    return Found(evidence, direct="\n".join([*lines, "", NOTE]), settled=True, computed=True)


def _between_classes(rooms: dict[tuple[str, str], Room], at: str) -> Found:
    """ "Free rooms now" in a break, or before the first and after the last class of the day."""
    slots = sorted(_slots(rooms), key=lambda slot: str(slot["starts"]))
    first, last = str(slots[0]["starts"]), str(slots[-1]["ends"])
    if at < first:
        said = f"Classes start at **{first}**, so no room has a class at {at}. [1]"
    elif at >= last:
        said = f"The last class of the day ends at **{last}**, so no room has a class at {at}. [1]"
        said += " Whether a building is still open then isn't in the records."
    else:
        said = f"{at} is in a break between two classes, so no room has a class then. [1]"
    document = next(iter(rooms.values())).classes[0][1]
    printed = ", ".join(f"{slot['starts']} to {slot['ends']}" for slot in slots)
    source = [evidence_from(document, 1, "Slots", printed)]
    return Found(source, direct=said, choices=["Which rooms are free tomorrow at 14:05?"], computed=True)


def _is_lab(name: str, room: Room) -> bool:
    return "Lab" in name or 2 * sum(item.is_lab for item, _ in room.classes) > len(room.classes)


def _free_rooms(
    rooms: dict[tuple[str, str], Room], wanted: Lookup, blocks: Sequence[str] = (), labs: bool = False
) -> Found | None:
    """The rooms of the timetables without a class at one time: in some blocks, or only the labs."""
    window, when = window_of(wanted, _slots(rooms))
    if window is None:
        if wanted.at and rooms:
            return _between_classes(rooms, wanted.at)
        return Found(ask="At what time? For example: which classrooms are free on Monday at 14:05?")
    day = days_of(wanted)[0]
    if day in (0, 6) and not any(item.weekday == day for room in rooms.values() for item, _ in room.classes):
        return Found(
            missing=f"The class timetables have no classes on {DAYS[day]}, so no room is taken by one", final=True
        )
    held = {key: room for key, room in rooms.items() if key[0] and (not blocks or key[0] in blocks)}
    if labs:
        held = {key: room for key, room in held.items() if _is_lab(key[1], room)}
    if not held:
        where = listed([block.replace("AB", "Academic Block ") for block in blocks], "or")
        return Found(missing=f"The class timetables name no {'lab' if labs else 'room'} in {where}", final=True)
    free: dict[str, list[str]] = {}
    for (block, name), room in sorted(held.items()):
        taken = any(i.weekday == day and during(i.starts_at, i.ends_at, window) for i, _ in room.classes)
        free.setdefault(block, []).extend([] if taken else [name])
    what = "labs" if labs else "rooms"
    if any(free.values()):
        lines = [f"These {what} have no class on {DAYS[day]}{when}: [1]", ""]
    else:
        lines = [f"Every one of these {what} has a class on {DAYS[day]}{when}. [1]", ""]
    lines += [
        f"- **{block.replace('AB', 'Academic Block ')}**: {', '.join(names) or 'none'}" for block, names in free.items()
    ]
    if labs:
        lines += ["", "A lab can be locked when no class is held in it, so check with the lab staff first."]
    document = next(document for room in held.values() for _, document in room.classes)
    evidence = evidence_from(document, 1, "Class timetable", "\n".join(lines))
    return Found(
        [evidence], direct="\n".join([*lines, "", NOTE]), settled=True, computed=True, compared=len(blocks) > 1
    )
