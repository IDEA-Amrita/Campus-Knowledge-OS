"""Class timetable grids: a weekday per row and a clock interval per column."""
from dataclasses import dataclass, field
from datetime import time
import re

from app.processing.common.tables import Row

_CODE = re.compile(r"\b(\d{2}) ?([A-Z]{2,3}) ?(\d{3}[A-Z]?)\b")
# "23CSE214A 203" is a course followed by room A 203.
_ROOM_AFTER_CODE = re.compile(r"\b(\d{2}[A-Z]{2,3}\d{3})([A-Z] ?-?\d{3})\b")
_ROOM = re.compile(r"\s*\b([A-Z] ?-?\d{3})$")
_INTERVAL = re.compile(r"(\d{1,2})\s*[.:]?\s*(\d{2})\s*(?:[ap]\.?m\.?)?\s*(?:[^\w\s.:]|to)\s*(\d{1,2})\s*[.:]?\s*(\d{2})(?!\d)", re.I)
_DAY = re.compile(r"(?:sun|mon|tue|wed|thu|fri|sat)[a-z]{0,6}\.?", re.I)
# Matches the timetable API, where Sunday is 0.
_DAYS = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
# Says the room is used by another class then, not that this class meets.
_OCCUPIED = re.compile(r"\(?\s*(?:class\s+)?occupied\b[^)]*\)?", re.I)
# "Mon Slot 4 HW Lab" in a list of venues: another room for that one class.
_ONE_CLASS = re.compile(r"((?:sun|mon|tue|wed|thu|fri|sat)[a-z]*)\W+slot\W*(\d{1,2})\W+(.+)", re.I)


def _text(cell: str | None) -> str:
    return " ".join((cell or "").split())


def _clock(hour: str, minute: str) -> time | None:
    # Classes run from 8 in the morning to about 6 in the evening, which settles the half of the
    # day. The printed am and pm are ignored, because the originals contain slips such as 11.35 pm.
    value = int(hour) + (12 if int(hour) < 8 else 0)
    return time(value, int(minute)) if value < 24 and int(minute) < 60 else None


def _interval(cell: str | None) -> tuple[time, time] | None:
    if not (match := _INTERVAL.search(_text(cell))):
        return None
    starts, ends = _clock(match[1], match[2]), _clock(match[3], match[4])
    return (starts, ends) if starts and ends and starts < ends else None


def _minutes(slot: tuple[time, time]) -> int:
    return (slot[1].hour - slot[0].hour) * 60 + slot[1].minute - slot[0].minute


def _weekday(row: Row) -> tuple[int, int] | None:
    """Column and number of the weekday naming this row. Some grids leave the first column empty."""
    for column, cell in enumerate(row[:2]):
        if value := _text(cell).replace(" ", ""):
            return (column, _DAYS[value[:3].lower()]) if _DAY.fullmatch(value) else None
    return None


def _hours(tables: list[list[Row]]) -> tuple[list[Row], list[tuple[time, time] | None]] | None:
    """Rows below the clock headings, and the interval of each column."""
    for rows in tables:
        for index, row in enumerate(rows):
            slots = [_interval(cell) for cell in row]
            if sum(slot is not None for slot in slots) >= 4:
                return rows[index + 1:], slots
            if index + 1 < len(rows):
                # The start and end of each interval can sit in two rows.
                slots = [_interval(f"{_text(cell)} {_text(below)}") for cell, below in zip(row, rows[index + 1])]
                if sum(slot is not None for slot in slots) >= 4 and not any(_interval(cell) for cell in rows[index + 1]):
                    return rows[index + 2:], slots
    return None


# Column headings of the course lists below the grid. "Course Title (Venue)" is a name, not a venue.
_HEADINGS = (("name", r"course (name|title)|^(subject|title)$"), ("helpers", r"assist|co-?teach"),
             ("venue", r"^(venue|class ?room|room)"), ("faculty", r"faculty|in-?charge"))
_ROOM_KEY = re.compile(r"\b(R ?\d{1,2})\s*[-–]\s*([A-Z] ?-?\d{3})\b")
_HALL = re.compile(r"\bachala\b", re.I)
_PAUSE = re.compile(r"\W*(?:lunch|tea|interval|break|recess)(?:\W*(?:break|interval))?\W*", re.I)
_LAB_NOTE = re.compile(r"(?:the )?lab(?:oratory)?", re.I)


@dataclass
class Taught:
    """What the course lists say about one course, for its classes or for its labs."""
    name: str = ""
    venue: str = ""
    faculty: str = ""
    helpers: str = ""
    page: int = 1
    # Other rooms for single classes: {(weekday, slot number): room}.
    moved: dict[tuple[int, int], str] = field(default_factory=dict)


@dataclass
class Week:
    entries: list[dict] = field(default_factory=list)
    # {"number", "starts", "ends", "pause": weekdays} for each period of the day, whether or not a class uses it.
    slots: list[dict] = field(default_factory=list)


def _lines(cell: str | None) -> str:
    """The people or rooms in one cell. A long name can wrap onto a second line."""
    joined = ""
    for line in filter(None, map(_text, (cell or "").splitlines())):
        separate = joined and not re.search(r"[,&/-]$", joined) and re.match(r"(?:dr|mrs?|ms|prof)\b|ab ?[i\d]", line, re.I)
        joined += ("; " if separate else " " if joined else "") + line
    return joined


def _legend(tables: list[list[Row]], pages: list[int]) -> tuple[dict[str, Taught], dict[str, Taught]]:
    """The lists printed below the grid. Labs often have a list of their own, with other rooms and more staff."""
    classes: dict[str, Taught] = {}
    labs: dict[str, Taught] = {}
    for rows, page in zip(tables, pages):
        columns: dict[int, str] = {}
        found, venue_in_name = classes, False
        for row in rows:
            cells = [re.sub(r"^code (?=\d)|(?<=\d)[.*]$", "", _text(cell), flags=re.I) for cell in row]
            if _weekday(row):
                continue  # A row of the weekly grid.
            headings = {}
            for index, cell in enumerate(cells):
                kind = next((kind for kind, pattern in _HEADINGS if len(cell) < 60 and re.search(pattern, cell, re.I)), None)
                if kind:
                    headings[index] = kind
            if "name" in headings.values():
                columns = headings
                venue_in_name = any("(venue" in cell.lower() for cell in cells)
                found = labs if any(re.search(r"\blab", cells[index], re.I) for index in headings) else classes
                continue
            # Short lists are sometimes printed side by side, so a row can hold two courses.
            starts = [index for index, cell in enumerate(cells) if _CODE.fullmatch(cell)]
            for start, end in zip(starts, [*starts[1:], len(cells)]):
                code = "".join(_CODE.fullmatch(cells[start]).groups())
                entry = found.setdefault(code, Taught(page=page))
                for index in range(start + 1, end):
                    kind = columns.get(index)
                    printed = (row[index] or "").splitlines()
                    if kind == "venue":
                        for one in filter(None, (_ONE_CLASS.search(_text(line)) for line in printed)):
                            entry.moved[_DAYS[one[1][:3].lower()], int(one[2])] = one[3]
                        printed = [line for line in printed if not _ONE_CLASS.search(_text(line))]
                    value = cells[index] if kind == "name" else _lines("\n".join(printed))
                    if kind and value and not getattr(entry, kind):
                        setattr(entry, kind, value)
                entry.name = entry.name or next((cell for cell in cells[start + 1:end] if cell), "")
                if venue_in_name and (inside := re.fullmatch(r"(.+?)\s*\(([^()]+)\)", entry.name)) and not entry.venue:
                    entry.name, entry.venue = inside[1], inside[2]
    return classes, labs


def _numbers(tables: list[list[Row]], slots: list[tuple[time, time] | None]) -> dict[int, int]:
    """The printed slot number of each column."""
    for rows in tables:
        for row in rows:
            cells = [_text(cell) for cell in row]
            if len(row) != len(slots) or sum(bool(re.search(r"slot", cell, re.I)) for cell in cells) < 2:
                continue
            found = {index: re.fullmatch(r"\W*(?:slot)?\W*(\d{1,2})", cell, re.I) for index, cell in enumerate(cells)}
            return {index: int(match[1]) for index, match in found.items() if match and slots[index]}
    return {}


def parse_week(tables: list[list[Row]], pages: list[int] | None = None) -> Week:
    """Weekly classes. Empty when no table has weekday rows under clock intervals."""
    if (grid := _hours(tables)) is None:
        return Week()
    rows, slots = grid
    named = [_weekday(row) for row in rows]
    days = [(found[1], row) for found, row in zip(named, rows) if found]
    if not days:
        return Week()
    last = max(index for index, found in enumerate(named) if found)
    if any(found is None and sum(bool(_CODE.search(_text(cell))) for cell in row) >= 2 for found, row in zip(named[:last], rows)):
        return Week()  # Several groups share one weekday, so a row cannot be tied to one class.
    # "Interval" or "Lunch break" is often printed down the column, a few letters per row.
    down = ["".join(_text(row[index]) for _, row in days).replace(" ", "") for index in range(len(slots))]
    breaks = {index for index, slot in enumerate(slots) if index and not any(_CODE.search(_text(row[index])) for _, row in days)
              and ((slot and _minutes(slot) <= 20) or re.search(r"break|lunch|interval", down[index], re.I))}
    numbers = _numbers(tables, slots)
    # Some sections have lunch at another time on one day, so pauses are kept per weekday.
    periods = [{"number": numbers.get(index), "starts": f"{slot[0]:%H:%M}", "ends": f"{slot[1]:%H:%M}",
                "pause": [day for day, row in days if index in breaks or _PAUSE.fullmatch(_text(row[index]))]}
               for index, slot in enumerate(slots) if slot]
    classes, labs = _legend(tables, pages or [1] * len(tables))
    printed = " ".join(_text(cell) for rows in tables for row in rows for cell in row)
    rooms = {key.replace(" ", ""): room for key, room in _ROOM_KEY.findall(printed)}
    entries = []
    for day, row in days:
        index = 1
        while index < len(slots):
            last = index
            while last + 1 < len(slots) and row[last + 1] is None:
                last += 1
            content = _ROOM_AFTER_CODE.sub(r"\1 \2", " ".join(_OCCUPIED.sub(" ", _text(row[index])).split()))
            # "23ECE215 R3" uses the room list printed beside the grid.
            content = re.sub(r"\bR ?\d{1,2}$", lambda key: rooms.get(key[0].replace(" ", ""), key[0]), content)
            covered = [slot for at, slot in enumerate(slots[index:last + 1], index) if slot and at not in breaks]
            if index not in breaks and covered and re.search(r"[A-Za-z]{2}", content) and not _PAUSE.fullmatch(content):
                codes = list(dict.fromkeys("".join(match) for match in _CODE.findall(content)))
                code = codes[0] if len(codes) == 1 else ""
                known, in_lab = classes.get(code) or labs.get(code) or Taught(), labs.get(code)
                title = known.name or content
                # Whatever else the cell says: "Lab", or a note such as "Discussion Hour PG Lab".
                note = _ROOM.sub("", _CODE.sub(" ", content)).strip(" -–—:().*") if known.name else ""
                if known.name and known.name.casefold() in note.casefold():
                    note = re.sub(re.escape(known.name), " ", note, flags=re.I).strip(" -–—:.*")
                # "Data Science (CP Lab II)" is a lab class and its room.
                inside = re.fullmatch(r"\(?([^()]*\blab\b[^()]*)\)?", note, re.I) if known.name and "(" in content else None
                if inside:
                    note = "Lab"
                hall = _HALL.search(note)
                if hall:
                    note = " ".join(_HALL.sub(" ", note).split())
                if note.casefold() == known.name.casefold():
                    note = ""
                session = bool(_LAB_NOTE.fullmatch(note))
                if session:
                    note = ""
                    title += "" if re.search(r"\blab", title, re.I) else " (Lab)"
                elif note:
                    title += f" – {note}"
                # A lab meets in the lab's own room. Without one, the room of the lectures would be wrong.
                source = in_lab if in_lab and (session or code not in classes) else known
                usual = "" if note or (session and source is not in_lab and not re.search(r"\blab", known.name, re.I)) else source.venue
                moved = next((known.moved[day, numbers[at]] for at in range(index, last + 1)
                              if (day, numbers.get(at)) in known.moved), None)
                usual = moved or usual
                # A room printed in the cell replaces the usual venue.
                room = _ROOM.search(content) if code and content != code else None
                if room and title == content:
                    title = code
                entries.append({"weekday": day, "starts_at": covered[0][0], "ends_at": covered[-1][1], "title": title[:255],
                                "course_code": code or None, "room": (room[1] if room else inside[1].strip() if inside else "Achala" if hall else usual)[:100] or None,
                                "faculty": source.faculty[:255] or None, "helpers": source.helpers[:255] or None,
                                "details_page": source.page})
            index = last + 1
    return Week(entries, periods)


def parse_timetable(tables: list[list[Row]]) -> list[dict]:
    return parse_week(tables).entries


def advisors(tables: list[list[Row]], text: str) -> dict[str, list[str]]:
    """The class advisors in the heading, with addresses from the page text because tables lose underscores."""
    for rows in tables:
        for row in rows[:4]:
            for index, cell in enumerate(row):
                if not (match := re.match(r"\s*class advis[eo]rs?\s*:?", cell or "", re.I)):
                    continue
                names = cell[match.end():].strip() or next((value for value in row[index + 1:] if _text(value)), "")
                names = re.sub(r"[\s–-]*\d{6,}", " ", names)
                people = [_text(name) for name in re.split(r"\n|(?<=[a-z]) (?=(?:Dr|Mr|Ms|Mrs|Prof)\b)", names)]
                people = [re.sub(r"[\s,&]+(?:and)?$| and$", "", name) for name in people if re.match(r"(?:Dr|Mr|Ms|Mrs|Prof)\b", name)]
                emails = list(dict.fromkeys(re.findall(r"[\w.+-]+@cb\.amrita\.edu\b", text)))
                return {"names": people[:4], "emails": emails[:4]}
    return {"names": [], "emails": []}


def describe_timetable(entries: list[dict], tables: list[list[Row]]) -> str:
    """The week as plain sentences, then the course list, so passages never depend on column positions."""
    names = {number: name for name, number in zip(("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"), range(7))}
    lines = []
    for entry in entries:
        code = f" ({entry['course_code']})" if entry["course_code"] and entry["course_code"] not in entry["title"] else ""
        room = f", venue {entry['room']}" if entry["room"] else ""
        faculty = f", taught by {entry['faculty']}" if entry.get("faculty") else ""
        lines.append(f"{names[entry['weekday']]} {entry['starts_at']:%H:%M} to {entry['ends_at']:%H:%M}: {entry['title']}{code}{room}{faculty}")
    for rows in tables:
        for row in rows:
            cells = [_text(cell) for cell in row]
            if not _weekday(row) and any(_CODE.fullmatch(cell) for cell in cells):
                lines.append(" | ".join(filter(None, cells)))
    return "\n".join(lines)
