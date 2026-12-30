"""What the exam schedules say besides the dates: the hours of the sessions, the halls and the supplementary exams."""

import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CampusChunk, Document, ExamEntry
from app.processing.campus.calendar import say_date
from app.processing.common.text_dates import find_dates
from app.schemas.auth import CurrentUser
from app.services import people_service
from app.services.lookup_service import EXAM_NAMES, Found, evidence_from, listed
from app.services.programmes import ALIASES, course_score
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

_CLOCKS = re.compile(r"(\d{1,2})[:.](\d{2})\s*([AP]M)\s*to\s*(\d{1,2})[:.](\d{2})\s*([AP]M)", re.IGNORECASE)
_LASTS = re.compile(r"end-?\s*semester\s+examination\s+of\s+(\w+)[\s-]hours?\s+duration", re.IGNORECASE)
_SUPPLEMENTARY = re.compile(r"Supplementary\s+Exam\w*\s+Schedule", re.IGNORECASE)
_SESSIONS = {"FN": "forenoon", "AN": "afternoon"}


def _minutes(hour: str, minute: str, half: str) -> int:
    return (int(hour) % 12 + (12 if half.upper() == "PM" else 0)) * 60 + int(minute)


async def hours(db: AsyncSession, user: CurrentUser, exam_type: str | None) -> Found | None:
    """ "What time is the mid sem exam" and "how long is the end sem": the last schedules and the regulations say it."""
    entry = ExamEntry
    rows = await db.execute(
        select(entry, Document)
        .join(Document, Document.id == entry.document_id)
        .where(reader_scope(user), entry.exam_type.in_([exam_type] if exam_type else ["midterm", "end_semester"]))
        .order_by(entry.academic_year.desc(), entry.exam_date.desc())
    )
    by_kind: dict[str, list[tuple[ExamEntry, Document]]] = {}
    for item, document in rows:
        known = by_kind.setdefault(item.exam_type, [])
        if not known or known[0][0].academic_year == item.academic_year:
            known.append((item, document))
    said: list[str] = []
    evidence: list[Evidence] = []
    for kind in ("midterm", "end_semester"):
        if kind not in by_kind:
            continue
        found = by_kind[kind]
        sessions: dict[tuple[int, int], str] = {}
        example: tuple[ExamEntry, Document] | None = None
        for item, document in found:
            for clock in _CLOCKS.finditer(item.session):
                parts = clock.groups()
                start, end = _minutes(*parts[:3]), _minutes(*parts[3:])
                sessions.setdefault((start, end), f"{int(parts[0])}:{parts[1]} {parts[2].upper()} to "
                                                  f"{int(parts[3])}:{parts[4]} {parts[5].upper()}")  # fmt: skip
                example = example or (item, document)
        name, year = EXAM_NAMES[kind].lower(), found[0][0].academic_year
        if example:
            lengths = {end - start for start, end in sessions}
            item, document = example
            times = [text for _, text in sorted(sessions.items())]
            evidence.append(evidence_from(document, item.page_number, "Exam schedule", "\n".join(times)))
            long = f" of {lengths.pop() / 60:g} hours each" if len(lengths) == 1 else ""
            sessions_said = f"{len(times)} sessions{long}" if len(times) > 1 else "one session"
            said.append(
                f"The last {name} exams ({year}) were held in {sessions_said}: {listed(times)} [{len(evidence)}]."
            )
        elif kind == "end_semester":
            lasting = await _end_semester_length(db, user)
            if lasting:
                evidence.append(lasting[0])
                said.append(
                    f"The end semester exam of a lecture course takes **{lasting[1]} hours** [{len(evidence)}]."
                )
            item, document = found[0]
            named = sorted({part for one, _ in found for part in one.session.split(" or ") if part}, reverse=True)
            evidence.append(evidence_from(document, item.page_number, "Exam schedule", ", ".join(named)))
            said.append(
                f"The last end semester schedule ({year}) lists {listed([_one(n.lower()) for n in named])} session, "
                f"without the hours [{len(evidence)}]."
            )
    if not said:
        return None
    said.append("The session of each paper is printed in the schedule, which comes out before the exams.")
    return Found(evidence, " ".join(said), settled=True, computed=True, choices=["Exam dates"])


def _one(name: str) -> str:
    return f"{'an' if name[:1] in 'aeiou' else 'a'} {name}"


async def _end_semester_length(db: AsyncSession, user: CurrentUser) -> tuple[Evidence, str] | None:
    if user.department_code not in ALIASES:
        return None  # These are the regulations of the B.Tech programmes.
    rows = await db.execute(
        select(CampusChunk, Document)
        .join(Document, Document.id == CampusChunk.document_id)
        .where(reader_scope(user), CampusChunk.content.op("~*")(r"examination\s+of\s+\w+[\s-]hours?\s+duration"))
        .order_by(Document.created_at.desc())
    )
    for chunk, document in rows:
        if found := _LASTS.search(chunk.content):
            quoted = " ".join(chunk.content[max(0, found.start() - 40) : found.end() + 80].split())
            return evidence_from(document, chunk.page_number, "Regulations", quoted), found[1].lower()
    return None


async def halls(db: AsyncSession, user: CurrentUser) -> Found | None:
    """ "Which hall is my os exam in": no document says it, and the exam office knows."""
    office = await people_service.asked_about(db, user, "exam office number")
    if office is None or not office.direct:
        return None
    _, _, lines = office.direct.partition("\n\n")
    said = "The documents I have don't say which hall an exam is in or who sits where. The exam office knows:"
    return Found(office.evidence, f"{said}\n\n{lines}", settled=True, choices=["Exam dates", "Exam timings"])


async def supplementary(db: AsyncSession, user: CurrentUser, course: str | None, today: date) -> Found | None:
    """The supplementary exams of the newest schedule: of one course, or when they are held."""
    rows = await db.execute(
        select(CampusChunk, Document)
        .join(Document, Document.id == CampusChunk.document_id)
        .where(reader_scope(user), Document.title.ilike("%exam schedule%supplementary%"))
        .order_by(Document.created_at.desc(), CampusChunk.page_number)
    )
    by_document: dict[str, list[tuple[CampusChunk, Document]]] = {}
    for chunk, document in rows:
        by_document.setdefault(document.title or "", []).append((chunk, document))
    if user.department_code in ALIASES:
        by_document = {title: rows for title, rows in by_document.items() if "B.Tech" in title}
    if not by_document:
        return None
    if course:
        lines: dict[str, tuple[int, Document]] = {}
        for chunks in by_document.values():
            for chunk, document in chunks:
                for line in chunk.content.splitlines():
                    named = line.rpartition(": ")[2]
                    if course.upper() in line or course_score(course, None, named) >= 0.95:
                        lines.setdefault(line, (chunk.page_number, document))
        if lines:
            evidence, said = [], []
            for line, (page, document) in list(lines.items())[:8]:
                day = next(iter(find_dates(line)), None)
                evidence.append(evidence_from(document, page, "Supplementary exams", line))
                code = re.search(r"\b\d{2}[A-Z]{2,4}\d{3}\b", line)
                session = _SESSIONS.get(next(iter(re.findall(r"\b(FN|AN)\b", line)), ""), "")
                when = f"{say_date(day)}{f', {session}' if session else ''}" if day else "date not readable"
                said.append(f"- {line.rpartition(': ')[2]}{f' ({code[0]})' if code else ''}: {when} [{len(evidence)}]")
            over = all((day := next(iter(find_dates(line)), None)) and day < today for line in lines)
            opening = f"The newest supplementary schedule has these exams of {course}:"
            after = "\n\nThese are over. No later schedule has been added yet." if over else ""
            return Found(evidence, f"{opening}\n\n" + "\n".join(said) + after, settled=True)
    evidence, said = [], []
    for chunks in by_document.values():
        dates = sorted(day for chunk, _ in chunks for day in find_dates(chunk.content.split("Date, Day", 1)[-1]))
        if not dates:
            continue
        first, last, (chunk, document) = dates[0], dates[-1], chunks[0]
        evidence.append(
            evidence_from(document, chunk.page_number, "Supplementary exams", f"{say_date(first)}\n{say_date(last)}")
        )
        whose = next(
            (name for name in ("B.Tech", "M.Tech", "Int M.Sc") if name in (document.title or "")), "the others"
        )
        verb = "ran" if last < today else "runs"
        said.append(
            f"The newest supplementary exam schedule for {whose} {verb} from **{say_date(first)}** to "
            f"**{say_date(last)}** [{len(evidence)}]."
        )
    if not said:
        return None
    if all(find_dates(text) and max(find_dates(text)) < today for text in said):
        said.append("No later one has been added yet.")
    return Found(evidence, " ".join(said), settled=True, computed=True)
