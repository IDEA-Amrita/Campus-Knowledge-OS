"""Class timetable grids: a weekday per row and a clock interval per column."""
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
_OCCUPIED = re.compile(r"\(?\s*(?:class\s+)?occupied\s+by\b[^)]*\)?", re.I)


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


def _legend(tables: list[list[Row]]) -> dict[str, dict[str, str]]:
    """Course name and venue from the lists printed below the grid."""
    found: dict[str, dict[str, str]] = {}
    for rows in tables:
        columns: dict[str, int] = {}
        for row in rows:
            cells = [_text(cell) for cell in row]
            if _weekday(row):
                continue  # A row of the weekly grid.
            headings = {name: index for index, cell in enumerate(cells)
                        for name, pattern in (("name", r"course (name|title)|^(subject|title)$"), ("venue", r"^(venue|class ?room|room)"))
                        if re.search(pattern, cell, re.I)}
            if "name" in headings:
                columns = headings
                continue
            code_at = next((index for index, cell in enumerate(cells) if _CODE.fullmatch(cell)), None)
            if code_at is None:
                continue
            code = "".join(_CODE.fullmatch(cells[code_at]).groups())
            name = cells[columns["name"]] if "name" in columns else next((cell for cell in cells[code_at + 1:] if cell), "")
            venue = "; ".join(filter(None, map(str.strip, (row[columns["venue"]] or "").splitlines()))) if "venue" in columns else ""
            entry = found.setdefault(code, {"name": "", "venue": ""})
            entry["name"] = entry["name"] or name
            entry["venue"] = entry["venue"] or venue
    return found


def parse_timetable(tables: list[list[Row]]) -> list[dict]:
    """Weekly classes. Empty when no table has weekday rows under clock intervals."""
    if (grid := _hours(tables)) is None:
        return []
    rows, slots = grid
    named = [_weekday(row) for row in rows]
    days = [(found[1], row) for found, row in zip(named, rows) if found]
    if not days:
        return []
    last = max(index for index, found in enumerate(named) if found)
    if any(found is None and sum(bool(_CODE.search(_text(cell))) for cell in row) >= 2 for found, row in zip(named[:last], rows)):
        return []  # Several groups share one weekday, so a row cannot be tied to one class.
    # "Interval" or "Lunch break" is often printed down the column, a few letters per row.
    down = ["".join(_text(row[index]) for _, row in days).replace(" ", "") for index in range(len(slots))]
    breaks = {index for index, slot in enumerate(slots) if index and not _CODE.search(down[index])
              and ((slot and _minutes(slot) <= 20) or re.search(r"break|lunch|interval", down[index], re.I))}
    legend, entries = _legend(tables), []
    for day, row in days:
        index = 1
        while index < len(slots):
            last = index
            while last + 1 < len(slots) and row[last + 1] is None:
                last += 1
            content = _ROOM_AFTER_CODE.sub(r"\1 \2", " ".join(_OCCUPIED.sub(" ", _text(row[index])).split()))
            covered = [slot for at, slot in enumerate(slots[index:last + 1], index) if slot and at not in breaks]
            if index not in breaks and covered and re.search(r"[A-Za-z]{2}", content):
                codes = list(dict.fromkeys("".join(match) for match in _CODE.findall(content)))
                known = legend.get(codes[0], {}) if len(codes) == 1 else {}
                title = known.get("name") or content
                # Whatever else the cell says: "Lab", or a note such as "Discussion Hour PG Lab".
                note = _ROOM.sub("", _CODE.sub(" ", content)).strip(" -–—:()") if known.get("name") else ""
                if note.casefold() == known.get("name", "").casefold():
                    note = ""
                if re.fullmatch(r"(?:the )?lab(?:oratory)?", note, re.I):
                    note = ""
                    title += "" if re.search(r"\blab", title, re.I) else " (Lab)"
                elif note:
                    title += f" – {note}"
                # A room printed in the cell replaces the usual venue.
                room = _ROOM.search(content) if len(codes) == 1 and content != codes[0] else None
                if room and title == content:
                    title = codes[0]
                entries.append({"weekday": day, "starts_at": covered[0][0], "ends_at": covered[-1][1], "title": title[:255],
                                "course_code": codes[0] if len(codes) == 1 else None, "room": (room[1] if room else "" if note else known.get("venue", ""))[:100] or None})
            index = last + 1
    return entries


def describe_timetable(entries: list[dict], tables: list[list[Row]]) -> str:
    """The week as plain sentences, then the course list, so passages never depend on column positions."""
    names = {number: name for name, number in zip(("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"), range(7))}
    lines = []
    for entry in entries:
        code = f" ({entry['course_code']})" if entry["course_code"] and entry["course_code"] not in entry["title"] else ""
        room = f", venue {entry['room']}" if entry["room"] else ""
        lines.append(f"{names[entry['weekday']]} {entry['starts_at']:%H:%M} to {entry['ends_at']:%H:%M}: {entry['title']}{code}{room}")
    for rows in tables:
        for row in rows:
            cells = [_text(cell) for cell in row]
            if not _weekday(row) and any(_CODE.fullmatch(cell) for cell in cells):
                lines.append(" | ".join(filter(None, cells)))
    return "\n".join(lines)
