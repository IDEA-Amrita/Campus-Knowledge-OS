"""Reads the academic calendar: one table a month, with a row for each day."""

import re
from datetime import date, datetime
from typing import Any

_MONTH = re.compile(r"[A-Z][a-z]{2}-\d{2}")
_FOLLOWS = re.compile(r"\b((?:Mon|Tues|Wednes|Thurs|Fri)day)['\u2019]s\b(?:\s*Time\s?table)?")
_COUNTED = re.compile(r"CD ?(\d+)")
# Whose class days a column counts. The first years of the B.Tech and of the other programmes start apart.
OTHER_FIRST_YEARS = "1 other"
_COLUMNS = (
    ("4", re.compile(r"\bIV\b")),
    ("3", re.compile(r"\bIII\b")),
    ("2", re.compile(r"^II\b(?!.*AISL)")),
    (OTHER_FIRST_YEARS, re.compile(r"^I\b.*\b(?:Int|B\.?Sc|M\.? ?Tech)", re.IGNORECASE)),
    ("1", re.compile(r"^I\b.*\b(?:ASC|ASE|ASAI|B\.? ?Tech)")),
)
_WORKING = "W"


def read_calendar(tables: list[list[list[str | None]]], table_pages: list[int]) -> list[dict[str, Any]]:
    """Each day as {"date", "holiday", "status", "notes", "follows", "classes", "page"}.

    "classes" has the number of the class day for each year of study that has classes then. The list is empty for any
    other document."""
    days: list[dict[str, Any]] = []
    for table, page in zip(tables, table_pages, strict=True):
        cells = [[" ".join((cell or "").split()) for cell in row] for row in table]
        head = next((row for row in cells if row[:3] == ["Date", "Day", "Status"]), None)
        month = next((row[0] for row in cells if _MONTH.fullmatch(row[0])), None)
        if head is None or month is None or head[-1] != "Particulars":
            continue
        first = datetime.strptime(month, "%b-%y").date()
        columns = {
            group: place
            for place, title in reversed(list(enumerate(head)))
            for group in [next((name for name, pattern in _COLUMNS if pattern.search(title)), None)]
            if group and 3 <= place < len(head) - 1
        }
        for row in cells:
            if not row[0].isdigit():
                continue
            try:
                day = first.replace(day=int(row[0]))
            except ValueError:
                continue
            if f"{day:%a}" != row[1][:3]:
                # The printed weekday contradicts the date, so neither can be trusted.
                continue
            # A note can stretch over the columns that count the class days.
            notes = " ".join(cell for cell in row[3:] if cell and not _COUNTED.fullmatch(cell))
            named = set(_FOLLOWS.findall(notes))
            counted = {group: _COUNTED.fullmatch(row[place]) for group, place in columns.items() if place < len(row)}
            days.append(
                {
                    "date": day.isoformat(),
                    "holiday": "holiday" in row[2].lower(),
                    "status": "" if row[2] == _WORKING else row[2],
                    "notes": notes,
                    # On a working Saturday the classes of another weekday are held.
                    "follows": named.pop() if len(named) == 1 else None,
                    "classes": {group: int(day_number[1]) for group, day_number in counted.items() if day_number},
                    "page": page,
                }
            )
    return days


def say_date(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B %Y}"


def describe_day(day: dict[str, Any]) -> str:
    what = [day["status"] or "working day", day["notes"]]
    return f"{say_date(date.fromisoformat(day['date']))}: {'; '.join(filter(None, what))}"


def describe_calendar(days: list[dict[str, Any]], pages: int) -> list[str]:
    """The text of each page, with every day, so that nobody has to guess about the ones left out."""
    texts = []
    for page in range(1, pages + 1):
        shown = [day for day in days if day["page"] == page]
        listed = [describe_day(day) for day in shown]
        heading = f"{date.fromisoformat(shown[0]['date']):%B %Y}" if shown else ""
        texts.append("\n".join([heading, *listed]).strip())
    return texts
