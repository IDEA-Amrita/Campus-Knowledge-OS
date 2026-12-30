"""The class advisors of every batch, from the lists that the college prints each year."""

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.schemas.auth import CurrentUser
from app.services.lookup_service import Found, evidence_from, listed
from app.services.rbac import reader_scope

_CODES = {"CSE AIE": "AIE", "CSE(AI)": "AIE", "CSE-CYS": "CYS", "EDN": "ED", "MECH": "MEE"}
Listed = tuple[dict[str, Any], Document]


def class_of(row: dict[str, Any]) -> tuple[str, str]:
    """ "ECE" with "CCE A" is the class CCE A, and "CSE AIE" with "A Batch" is AIE A."""
    name = re.sub(r" Batch$", "", row["class"])
    found = re.fullmatch(r"(?:([A-Z]{3})[ -]*)?([A-H])?", name)
    code = (found[1] if found else None) or (name if row["pg"] and name else row["department"])
    return _CODES.get(name, _CODES.get(code, code)), (found[2] or "") if found else ""


async def everyone(db: AsyncSession, user: CurrentUser) -> list[Listed]:
    documents = await db.scalars(
        select(Document)
        .where(reader_scope(user), Document.metadata_json["extraction"].has_key("class_advisors"))
        .order_by(Document.created_at.desc())
    )
    return [(row, one) for one in documents for row in one.metadata_json["extraction"]["class_advisors"]]


def _said(row: dict[str, Any]) -> str:
    return f"**{row['name']}**" + (f" ({row['email']})" if row["email"] else "")


def _words(name: str) -> set[str]:
    return {word for word in re.findall(r"[a-z]+", name.lower()) if len(word) > 3}


def _row_of(name: str, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The row of a person. Two advisors of one class can share a surname, and then the initials decide."""

    def letters(value: str) -> set[str]:
        plain = re.sub(r"\b(?:dr|mr|mrs|ms|prof)\b", " ", value.lower())
        return set("".join(word for word in re.findall(r"[a-z]+", plain) if len(word) <= 2))

    alike = [row for row in rows if _words(row["name"]) & _words(name)]
    return max(alike, key=lambda row: len(letters(row["name"]) & letters(name)), default=None)


async def batches_of(db: AsyncSession, user: CurrentUser, code: str) -> list[int]:
    rows = [row for row, _ in await everyone(db, user) if not row["pg"] and row["batch"] and class_of(row)[0] == code]
    return sorted({row["batch"] for row in rows})


async def of_batch(
    db: AsyncSession, user: CurrentUser, code: str, batch: int, pg: bool, printed: dict[str, tuple[Document, list[str]]]
) -> Found | None:
    """The advisors of every class of a batch. The names on the timetables, given by section, come first."""
    rows = [
        (row, document)
        for row, document in await everyone(db, user)
        if row["pg"] == pg and row["batch"] in (batch, None) and class_of(row)[0] == code
    ]
    sections: dict[str, list[dict[str, Any]]] = {}
    for row, _ in rows:
        if not row["coordinates"] and "coordinator" not in row["class"].lower():
            sections.setdefault(class_of(row)[1], []).append(row)
    if not sections and not printed:
        return None
    evidence = []
    if rows:
        named = [f"{row['department']} {row['class']}: {row['name']}, {row['email'] or ''}" for row, _ in rows]
        content = "\n".join([f"{code}, {batch}", *named])
        evidence.append(evidence_from(rows[0][1], rows[0][0]["page"], "Class advisors", content))
    lines = []
    for section in sorted({*sections, *printed} - {""}) or [""]:
        held = sections.get(section, [])
        document, names = printed.get(section, (None, []))
        people = [{**(_row_of(name, held) or {"email": None}), "name": name} for name in names] or held
        if document and any(not one["email"] for one in people):
            evidence.append(
                evidence_from(document, 1, "Class timetable", f"{code} {section}, class advisors: {listed(names)}")
            )
            mark = f"[{len(evidence)}]"
        else:
            mark = "[1]"
        lines.append(f"| {code} {section} | {', '.join(_said(one) for one in people)} {mark} |")
    opening = f"The class advisors of the {code} {batch} batch:"
    text = "\n".join([opening, "", "| Class | Class advisors |", "|---|---|", *lines])
    if coordinators := [_said(row) for row, _ in rows if row["coordinates"]]:
        text += f"\n\nBatch coordinator{'s' if len(coordinators) > 1 else ''}: {listed(coordinators)}. [1]"
    return Found(evidence, direct=text, settled=True, computed=True)


async def of_class(
    db: AsyncSession, user: CurrentUser, code: str, section: str, batch: int, pg: bool, printed: list[str]
) -> Found | None:
    """The advisors of one class. The names on its timetable are newer than the yearly list, so they come first."""
    rows = [
        (row, document)
        for row, document in await everyone(db, user)
        if row["pg"] == pg and row["batch"] in (batch, None) and class_of(row)[0] == code
    ]
    own = [one for one in rows if class_of(one[0])[1] in (section, "") and "coordinator" not in one[0]["class"].lower()]
    if not own:
        return None
    one_class = f"{code} {section}".strip() + f" ({batch} batch)"
    named = {name: _row_of(name, [row for row, _ in own]) for name in printed}
    others = [row for row, _ in own if row not in named.values()]
    if printed:
        people = [_said({**(row or {"email": None}), "name": name}) for name, row in named.items()]
        said = f"The class advisor{'s are' if len(people) > 1 else ' is'} {listed(people)} for {one_class}."
        if others:
            said += f" The advisor list of the year names {listed([_said(row) for row in others])} as well."
    else:
        people = [_said(row) for row in others]
        said = f"The class advisor{'s are' if len(people) > 1 else ' is'} {listed(people)} for {one_class}."
    coordinators = [row for row, _ in rows if row["coordinates"] and row not in others]
    if coordinators and not printed:
        said += f" Batch coordinator{'s' if len(coordinators) > 1 else ''}: {listed([_said(r) for r in coordinators])}."
    document = own[0][1]
    content = "\n".join(f"{row['department']} {row['class']}: {row['name']}, {row['email'] or ''}" for row, _ in rows)
    evidence = evidence_from(document, own[0][0]["page"], "Class advisors", f"{one_class}\n{content}")
    return Found([evidence], direct=said, settled=True)
