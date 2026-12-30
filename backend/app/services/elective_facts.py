"""The courses that students choose: the places a curriculum keeps for electives, and its notes below the course lists
about free electives, NPTEL courses and Live-in-Labs."""

import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import CurriculumChunk, CurriculumCourse, Document
from app.schemas.auth import CurrentUser
from app.services.lookup_service import DAYS, Found, evidence_from, programme_titles
from app.services.programmes import called, match_programme
from app.services.rbac import reader_scope
from app.services.timetable_service import Week, span, table

_MARK = r"^\s*\*{0,3}\s*"
_NOTES = {
    "free": re.compile(rf"{_MARK}Free Electives?\W+(?:This )?(?:will )?includes?\b", re.IGNORECASE | re.MULTILINE),
    "professional": re.compile(
        rf"{_MARK}Professional Electives?\W+(?:Electives? )?categori[sz]ed\b", re.IGNORECASE | re.MULTILINE
    ),
    "live": re.compile(rf"{_MARK}Live\W?in\W{{0,2}}Labs?\W+Students undertaking\b", re.IGNORECASE | re.MULTILINE),
}
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6}
_KINDS = {"free": r"\b(?:free|open)\b", "professional": r"\bprof\w*|\bprogram\w*"}


def notes_in(text: str) -> dict[str, str]:
    """{"free": "Free Electives will include courses offered by..."}, each up to its last full stop."""
    starts = sorted((found.start(), kind) for kind, pattern in _NOTES.items() for found in pattern.finditer(text))
    notes = {}
    for (start, kind), (end, _) in zip(starts, [*starts[1:], (len(text), "")], strict=False):
        note = " ".join(text[start:end].split()).strip("* ")
        # The note on free electives ends with the name of a centre in brackets.
        ends = {"live": r".*?higher semester\b", "free": r".*?Studies\)|[^#]*\."}
        if ending := re.match(ends.get(kind, r"[^#]*\."), note):
            note = re.sub(r"\s*/\s*(?=[A-Z])", " / ", ending[0]).replace(" -(", " (").replace(" - (", " (")
            notes[kind] = re.sub(r"(?<=\w)-\s(?=[A-Z])", "-", note).rstrip(" .")
    return notes


async def _curriculum(
    db: AsyncSession, user: CurrentUser, programme: str | None
) -> tuple[Document, str, dict[str, tuple[int, str]]] | None:
    """The curriculum of a programme, how it is called in an answer, and its notes with their pages."""
    titles = await programme_titles(db, user)
    known = {code: max(years.items())[1] for code, years in titles.items()}
    code = programme or match_programme(user.department_code, known)
    if not code or code not in titles:
        return None
    own = user.regulation_year if code == match_programme(user.department_code, known) else None
    regulation = own if own in titles[code] else max(titles[code])
    documents = await db.scalars(
        select(Document).where(
            reader_scope(user),
            Document.doc_type == "curriculum",
            Document.metadata_json["department_code"].as_string() == code,
            Document.metadata_json["regulation_year"].as_string() == regulation,
        )
    )
    document = documents.first()
    if document is None:
        return None
    chunk = CurriculumChunk
    query = select(chunk).where(chunk.document_id == document.id, chunk.course_id.is_(None))
    query = query.where(chunk.content.op("~*")(r"free electives?|live.?in.{0,2}labs?|nptel"))
    notes: dict[str, tuple[int, str]] = {}
    for passage in await db.scalars(query.order_by(chunk.page_number).options(defer(chunk.embedding))):
        for kind, note in notes_in(passage.content).items():
            if len(note) > len(notes.get(kind, (0, ""))[1]):
                notes[kind] = (passage.page_number, note)
    return document, f"{called(code, titles)} {regulation}", notes


def _places(document: Document, kind: str | None, number: int | None) -> list[tuple[int, dict[str, Any]]]:
    """The rows of the semester tables without a course code, such as "Free Elective I"."""
    found = []
    for semester, printed in sorted(document.metadata_json.get("extraction", {}).get("semesters", {}).items()):
        for row in printed.get("others", []):
            order = re.search(r"\b(?:([IV]+)|([1-6]))\W*$", row["name"])
            value = (_ROMAN.get(order[1] or "") or int(order[2] or 0)) if order else 0
            if "elective" not in row["name"].lower() or row.get("codes") or (number and value != number):
                continue
            if kind is None or re.search(_KINDS[kind], row["name"], re.IGNORECASE):
                # "PE / SP Professional Elective II" has the letters of its category in front.
                name = re.sub(
                    r"^.*?(?=\b(?:professional|free|open|humanities)\b)", "", row["name"], flags=re.IGNORECASE
                )
                found.append((int(semester), {**row, "name": name.partition(" (")[0].strip("*# ")}))
    return found


_ELECTIVE = re.compile(r"\belective\b|^(?:PE|FE|OE|HE) ?-?\d", re.IGNORECASE)


def in_the_week(week: Week) -> Found:
    """The elective places of one class timetable."""
    held = [item for item in week.classes if _ELECTIVE.search(item.title)]
    if not held:
        text = f"The timetable of {week.who} has no elective. [1]"
        return Found(week.sources([], [text]), direct=text, settled=True, computed=True)
    rows, last = [], -1
    for item in held:
        rows.append([f"**{DAYS[item.weekday]}**" if item.weekday != last else "", span(item), week.name(item)])
        rows[-1].append(item.room or "\u2013")
        last = item.weekday
    sources = week.sources(held, list(map(week.line, held)))
    marks = "".join(f"[{number}]" for number in range(1, len(sources) + 1))
    lines = [f"{week.who} has these elective classes: {marks}", "", *table(["Day", "Time", "Class", "Room"], rows)]
    lines += ["", "The timetable is the one of the whole class, so it doesn't say which elective each student chose."]
    lines += ["Ask for the electives of your programme to see what can be chosen."]
    return Found(sources, direct="\n".join(lines), settled=True, computed=True)


async def places(
    db: AsyncSession, user: CurrentUser, programme: str | None, kind: str | None, number: int | None, counted: bool
) -> Found | None:
    """ "What is free elective 1" and "how many electives do I have"."""
    curriculum = await _curriculum(db, user, programme)
    if curriculum is None:
        return None
    document, name, notes = curriculum
    rows = _places(document, kind, number)
    if not rows:
        return None
    pages: dict[int, list[str]] = {}
    for semester, row in rows:
        pages.setdefault(row["page"], []).append(f"Semester {semester}: {row['name']}, {row['credits']} credits")
    evidence = [
        evidence_from(document, page, "Course list", f"{name}\n" + "\n".join(lines)) for page, lines in pages.items()
    ]
    mark = {page: f"[{order}]" for order, page in enumerate(pages, 1)}
    label = f"{kind} elective" if kind else "elective"
    if len(rows) == 1:
        semester, row = rows[0]
        said = [
            f"**{row['name']}** is a place for a course you choose yourself: {row['credits']} credits in "
            f"semester {semester} of {name} {mark[row['page']]}."
        ]
    else:
        said = [f"{name} has **{len(rows)} places for {label}s**, for courses you choose yourself:", ""]
        said += ["| Semester | Place | Credits |", "|---|---|---|"]
        said += [f"| {semester} | {row['name']} {mark[row['page']]} | {row['credits']} |" for semester, row in rows]
    for one in [kind] if kind else [] if counted else ["professional", "free"]:
        if one in notes:
            page, note = notes[one]
            evidence.append(evidence_from(document, page, "Notes on electives", note))
            said += ["", f"The curriculum says: {note}. [{len(evidence)}]"]
    code = name.rpartition(" ")[0]
    choices = [f"{one.capitalize()} electives of {code}" for one in ([kind] if kind else ["professional", "free"])]
    return Found(evidence, "\n".join(said), settled=True, computed=True, choices=choices)


async def kinds(db: AsyncSession, user: CurrentUser, programme: str | None) -> Found | None:
    """ "Difference between professional elective and free elective"."""
    curriculum = await _curriculum(db, user, programme)
    if curriculum is None:
        return None
    document, name, notes = curriculum
    evidence, said, rows = [], [], []
    for kind in ("professional", "free"):
        if kind not in notes or not (held := _places(document, kind, None)):
            return None
        page, note = notes[kind]
        evidence.append(evidence_from(document, page, "Notes on electives", note))
        said.append(f"- **{kind.capitalize()} electives.** The curriculum says: {note}. [{len(evidence)}]")
        lines = [f"Semester {semester}: {row['name']}, {row['credits']} credits" for semester, row in held]
        evidence.append(evidence_from(document, held[0][1]["page"], "Course list", f"{name}\n" + "\n".join(lines)))
        when = ", ".join(dict.fromkeys(str(semester) for semester, _ in held))
        credits = sum(int(float(row["credits"] or 0)) for _, row in held)
        rows.append(f"| {kind.capitalize()} | {len(held)} [{len(evidence)}] | {when} | {credits} |")
    opening = (
        "You choose both yourself. **Professional electives** go deeper into your own field, and **free electives**"
        f" are for other interests. In {name}:"
    )
    table = ["| Elective | Places | Semesters | Credits in all |", "|---|---|---|---|", *rows]
    code = name.rpartition(" ")[0]
    choices = [f"Professional electives of {code}", f"Free electives of {code}"]
    return Found(evidence, "\n".join([opening, "", *said, "", *table]), settled=True, computed=True, choices=choices)


async def nptel(db: AsyncSession, user: CurrentUser, programme: str | None) -> Found | None:
    """How many NPTEL courses a student may take in place of electives, which stands in the note on electives."""
    curriculum = await _curriculum(db, user, programme)
    if curriculum is None or "nptel" not in curriculum[2].get("professional", (0, ""))[1].lower():
        return None
    document, name, notes = curriculum
    page, note = notes["professional"]
    evidence = [evidence_from(document, page, "Notes on electives", note)]
    said = f"The {name} curriculum lets NPTEL courses count as professional electives. It says: {note}. [1]"
    return Found(evidence, said, settled=True, computed=True, choices=["How many electives do I have"])


async def live_in_labs(
    db: AsyncSession, user: CurrentUser, programme: str | None, courses: Sequence[str]
) -> Found | None:
    """ "Is Live-in-Labs compulsory": the note says that it can take the place of an elective."""
    curriculum = await _curriculum(db, user, programme)
    if curriculum is None or "live" not in curriculum[2]:
        return None
    document, name, notes = curriculum
    page, note = notes["live"]
    item = CurriculumCourse
    rows = list(
        await db.scalars(
            select(item).where(item.document_id == document.id, item.course_code.in_(courses)).order_by(item.semester)
        )
    )
    evidence, lines = [], []
    for row in rows:
        credits = f"{row.credits.normalize():f} credits" if row.credits is not None else "no credits printed"
        when = f"semester {row.semester}" if row.semester else "no semester printed"
        line = f"{row.course_name} ({row.course_code}): {when}, {credits}"
        evidence.append(evidence_from(document, row.source_page or page, "Course list", line))
        lines.append(f"- {line} [{len(evidence)}]")
    evidence.append(evidence_from(document, page, "Notes on electives", note))
    said = [f"Live-in-Labs is **a choice, not compulsory**, in {name}. The curriculum says: {note}. [{len(evidence)}]"]
    if lines:
        said += ["", "It is listed as:", "", *lines]
    aims = await _aims(db, rows)
    if aims is not None:
        evidence.append(evidence_from(document, aims.page_number, "Live-in-Labs", aims.content))
        body = aims.content.split("\n", 2)[-1]
        points = [" ".join(part.split()) for part in re.split(r"(?:^|\n)\s*\d[.)]\s*", body) if part.strip()]
        said += ["", f"What it is about: [{len(evidence)}]", "", *(f"- {point}" for point in points)]
    return Found(evidence, "\n".join(said), settled=True, computed=True)


async def _aims(db: AsyncSession, rows: Sequence[CurriculumCourse]) -> CurriculumChunk | None:
    chunk = CurriculumChunk
    query = select(chunk).where(
        chunk.course_id.in_([row.id for row in rows]), chunk.metadata_json["part"].as_string() == "objectives"
    )
    return (await db.scalars(query.order_by(chunk.page_number).options(defer(chunk.embedding)).limit(1))).first()
