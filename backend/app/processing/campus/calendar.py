"""Reads the academic calendar: one table a month, with a row for each day."""

import re
from datetime import date, datetime
from typing import Any

_MONTH = re.compile(r"[A-Z][a-z]{2}-\d{2}")
_FOLLOWS = re.compile(r"\b((?:Mon|Tues|Wednes|Thurs|Fri)day)['\u2019]s\b(?:\s*Time\s?table)?")
_COUNTED = re.compile(r"CD ?\d+")
_WORKING = "W"


def read_calendar(tables: list[list[list[str | None]]], table_pages: list[int]) -> list[dict[str, Any]]:
    """Each day as {"date", "holiday", "status", "notes", "follows", "page"}. Empty for any other document."""
    days: list[dict[str, Any]] = []
    for table, page in zip(tables, table_pages, strict=True):
        cells = [[" ".join((cell or "").split()) for cell in row] for row in table]
        head = next((row for row in cells if row[:3] == ["Date", "Day", "Status"]), None)
        month = next((row[0] for row in cells if _MONTH.fullmatch(row[0])), None)
        if head is None or month is None or head[-1] != "Particulars":
            continue
        first = datetime.strptime(month, "%b-%y").date()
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
            days.append(
                {
                    "date": day.isoformat(),
                    "holiday": "holiday" in row[2].lower(),
                    "status": "" if row[2] == _WORKING else row[2],
                    "notes": notes,
                    # On a working Saturday the classes of another weekday are held.
                    "follows": named.pop() if len(named) == 1 else None,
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
    """The text of each page, with only the days that say more than that classes run."""
    texts = []
    for page in range(1, pages + 1):
        shown = [day for day in days if day["page"] == page]
        special = [describe_day(day) for day in shown if day["status"] or day["notes"]]
        heading = (
            f"{date.fromisoformat(shown[0]['date']):%B %Y}. Every day not listed is a working day." if shown else ""
        )
        texts.append("\n".join([heading, *special]).strip())
    return texts
