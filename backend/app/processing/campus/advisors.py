"""The yearly lists of class advisors: which teachers look after which class, with their e-mail addresses."""

import re
from typing import Any

from app.processing.common.names import person_name

_PERSON = re.compile(r"^(?:Dr|Mr|Ms|Mrs|Prof|Br)\b")
_BATCH = re.compile(r"\b(20\d\d) Batch\b", re.IGNORECASE)
_PG_CLASS = re.compile(r"^(?P<code>.*?) ?(?P<first>(?:20)?\d\d)(?: ?& ?(?P<second>(?:20)?\d\d))? Batch$")


def _email(cell: str) -> str | None:
    """ "m kumar@cb.example.edu _": the underscore is drawn as a line, so it is read at the end."""
    found = re.search(r"([\w.]+(?: [\w.]+)?)\s*@\s*([a-z.]+\.edu)", " ".join(cell.split()))
    return f"{found[1].strip('_').strip().replace(' ', '_')}@{found[2]}" if found else None


def read_advisors(tables: list[list[list[str | None]]], table_pages: list[int]) -> list[dict[str, Any]]:
    """One entry for each teacher of a class. An empty cell belongs to the one above it: cells span several rows."""
    if not any("Faculty Advisor" in (cell or "") for table in tables for row in table for cell in row):
        return []
    found: list[dict[str, Any]] = []
    batch: int | None = None
    department = name = ""
    since = 0  # Where the running class starts in the list.
    for table, page in zip(tables, table_pages, strict=True):
        for row in table:
            cells = [" ".join((cell or "").split()) for cell in row]
            if (named := _BATCH.search(" ".join(cells))) and "@" not in " ".join(cells):
                batch, department, name = int(named[1]), "", ""
            pg = len(cells) == 4
            if pg:
                cells = ["", *cells]  # The list of the PG programmes has no numbers.
            if len(cells) < 5 or not _PERSON.match(cells[3]):
                continue
            if cells[2]:
                name, since = cells[2], len(found)
            if cells[1] and not cells[2] and found:
                # The name of the department stands in the middle of its rows.
                for above in found[since:]:
                    above["department"] = cells[1]
            department = cells[1] or department
            person = re.sub(r"\s*(?:\(Batch Coord.*|- advisor|- Coordinator)$", "", cells[3])
            entry = {"department": department, "name": person_name(person), "email": _email(cells[4])}
            entry |= {"coordinates": "coord" in f"{name} {cells[3]}".lower(), "page": page}
            if not pg:
                found.append({**entry, "batch": batch, "class": name, "pg": False})
                continue
            years = _PG_CLASS.match(name)
            for year in filter(None, (years["first"], years["second"]) if years else (None,)):
                found.append({**entry, "batch": 2000 + int(year[-2:]), "class": years["code"], "pg": True})
            if not years:
                found.append({**entry, "batch": None, "class": name, "pg": True})
    return found
