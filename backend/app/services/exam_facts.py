"""Answer B.Tech exam date questions from the rows of the published schedules, without a language model."""
from datetime import date
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.access import SEARCHABLE, scope
from app.services.student_language import PROGRAMME_NAMES, WORD_LIKE_CODES, initials, possible_initials, semester_of, year_of

_MIDTERM = re.compile(r"\bmid ?-?(?:terms?|sems?|semester)\b|\bmids\b|\bperiodicals?\b", re.I)
_END = re.compile(r"\bend ?-?sem(?:ester)?s?\b|\bfinal exams?\b", re.I)
_EXAM = re.compile(r"\bexam\w*\b|\btests?\b", re.I)
_MISSED = re.compile(r"\bmissed\b|\bmake ?-?up\b|\bre-?tests?\b", re.I)
# Other documents answer these, or the schedule belongs to another programme.
_OTHER = re.compile(r"\b(seat\w*|halls?|rooms?|revaluat\w+|fees?|regist\w+|suppl\w+|arrears?|procedure|rules?|malpractice|calculators?|certificates?|marks?|"
                    r"weight\w*|syllabus|portions?|papers?|pyqs?|pattern|credits?|m\.?\s?tech|m\.?\s?sc|b\.?\s?sc|bsw|msw|ph\.?d|mass comm\w*|results?)\b", re.I)
_CODE = re.compile(r"\b\d{2} ?[A-Z]{3} ?\d{3}[A-Z]?\b", re.I)
_DATE = re.compile(r"(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(20\d{2})")
_SLOT_TIME = re.compile(r"Slot\s*-?\s*(\d)\s*:\s*(\d{1,2}[:.]\d{2}\s*[AP]M)\s*to\s*(\d{1,2}[:.]\d{2}\s*[AP]M)", re.I)
PROGRAMMES = ("CSE", "ECE", "EEE", "MEE", "CIE", "CHE", "AEE", "ARE", "CCE", "CYS", "ELC", "AIE", "AID")


def _programme(query: str) -> str | None:
    for code in PROGRAMMES:
        if re.search(rf"\b{code}\b", query, 0 if code in WORD_LIKE_CODES else re.I) or (
                code in PROGRAMME_NAMES and re.search(rf"\b(?:{PROGRAMME_NAMES[code]})\b", query, re.I)):
            return code
    return None


def schedule_rows(content: str) -> list[dict]:
    """Rows such as "Date & Day: 17.08.2026 Monday Slot 3 | CSE: 23CSE201 Name | EEE/ELC: 23EEE201 Name"."""
    times = {slot: f"{start} to {end}" for slot, start, end in _SLOT_TIME.findall(content)}
    rows, seen = [], set()
    for line in content.splitlines():
        head, *cells = line.split(" | ")
        match = _DATE.search(head)
        if match is None or not head.startswith("Date") or line in seen:
            continue
        seen.add(line)
        try:
            day = date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            continue
        slot = re.search(r"\bslot\s*-?\s*(\d)", head, re.I)
        half = re.search(r"\b(FN|AN)(?:\s*/\s*(FN|AN))?\b", head)
        session = f"Slot {slot[1]}" + (f", {times[slot[1]]}" if slot[1] in times else "") if slot else ""
        if half and not session:
            names = {"FN": "Forenoon", "AN": "Afternoon"}
            session = " or ".join(names[part] for part in half.groups() if part)
        for cell in cells:
            labels, separator, course = cell.partition(":")
            # A scan can garble the code, so any course number is enough to keep the exam.
            if separator and re.search(r"\d{2}", course):
                rows.append({"date": day, "session": session, "programmes": {label.strip().upper() for label in labels.split("/")},
                             "course": course.strip()})
    return rows


def _names(course: str) -> list[str]:
    return [part.strip(" -–—,/") for part in _CODE.split(course) if part.strip(" -–—,/")]


async def answer_exam_question(session: AsyncSession, user: dict, query: str) -> dict | None:
    """Return an answer payload, or None when the schedules do not settle the question."""
    midterm, end = bool(_MIDTERM.search(query)), bool(_END.search(query))
    if not (midterm or end or _EXAM.search(query)) or _OTHER.search(query):
        return None
    programme = _programme(query)
    codes = {code.upper().replace(" ", "") for code in _CODE.findall(query)}
    where, params = scope(user)
    documents = [dict(row) for row in (await session.execute(text(f"""
        SELECT d.id,d.metadata->>'title' AS title,d.metadata->'source'->>'url' AS source_url,
          array_agg(c.content ORDER BY c.ordinal) AS passages,array_agg(COALESCE(c.page_number,1) ORDER BY c.ordinal) AS pages,
          bool_or(COALESCE((c.metadata->>'ocr')::boolean,false)) AS ocr
        FROM documents d JOIN chunks c ON c.document_id=d.id JOIN document_versions v ON v.id=c.version_id
        WHERE {where} AND {SEARCHABLE} AND d.doc_type='campus'
          AND d.metadata->>'title' ~ 'Exam Schedule \\d{{4}}-\\d{{4}} · \\d{{4}} Admissions · B\\.Tech · (Midterm|End Semester|Missed Midterm)$'
          AND v.version_number=(SELECT max(latest.version_number) FROM document_versions latest WHERE latest.document_id=d.id)
        GROUP BY d.id ORDER BY title
    """), params)).mappings().all()]
    for document in documents:
        found = re.search(r"Schedule (\d{4})-\d{4} · (\d{4}) Admissions · B\.Tech · (.+)$", document["title"])
        document["starts"], document["batch"], document["kind"] = int(found[1]), int(found[2]), found[3]
    if not documents:
        return None
    latest = max(document["starts"] for document in documents)
    documents = [document for document in documents if document["starts"] == latest]
    named_batch = re.search(r"\b(20[12]\d)\b(?!\s*-\s*\d)", query)
    study_year = year_of(query) or ((semester + 1) // 2 if (semester := semester_of(query)) else None)
    batch = int(named_batch[1]) if named_batch else latest - study_year + 1 if study_year else None
    if _MISSED.search(query):
        kinds = {"Missed Midterm"}
    else:
        kinds = {kind for kind, asked in (("Midterm", midterm), ("End Semester", end)) if asked} or {"Midterm", "End Semester"}

    short = set(possible_initials(query)) - {(programme or "").lower()}
    plain = query.casefold()

    def asked_course(row: dict) -> bool:
        if codes:
            return any(code in row["course"].upper().replace(" ", "") for code in codes)
        return any(short & initials(name) or (len(name) > 6 and name.casefold() in plain) for name in _names(row["course"]))

    matches = []
    for document in documents:
        if document["kind"] in kinds and batch in (None, document["batch"]):
            for page_rows, page in ((schedule_rows(passage + "\n" + "\n".join(line for other in document["passages"] for line in other.splitlines()
                                                                              if _SLOT_TIME.search(line))), page)
                                    for passage, page in zip(document["passages"], document["pages"])):
                matches += [{**row, "document": document, "page": page} for row in page_rows if programme is None or programme in row["programmes"]]
    course = [row for row in matches if asked_course(row)]
    if codes and not course:
        return None
    if not course:
        if programme is None:
            return None
        if batch is None or len(kinds) > 1:
            batches = [batch] if batch else sorted({row["document"]["batch"] for row in matches}, reverse=True)
            options = [f"{programme} {year} batch {'mid term' if kind == 'Midterm' else 'end semester'} exam dates"
                       for year in batches for kind in sorted(kinds, reverse=True)
                       if any(row["document"]["batch"] == year and row["document"]["kind"] == kind for row in matches)]
            if not options:
                return None
            return {"answer": None, "abstained": True, "abstention_reason": "Which exam?" if batch else "Which batch? The year is the year of admission.",
                    "citations": [], "confidence": None, "mode": "exam", "warnings": [], "suggestions": options[:8]}
    chosen = course or matches
    if not chosen:
        return None
    unique = {(row["document"]["id"], row["date"], row["session"], row["course"]): row for row in chosen}
    chosen = sorted(unique.values(), key=lambda row: (row["date"], row["session"], row["course"]))
    listed = []
    for row in chosen:
        one_code = _CODE.findall(row["course"]) if len(_CODE.findall(row["course"])) == 1 else []
        batch_label = f"{row['document']['batch']} batch, {row['document']['kind'].lower()}"
        listed.append({"day": f"{row['date']:%A}, {row['date'].day} {row['date']:%B %Y}", "time": row["session"],
                       "title": (_names(row["course"]) or [row["course"]])[0] if one_code else row["course"],
                       "course_code": one_code[0] if one_code else None,
                       "room": batch_label if len({item["document"]["id"] for item in chosen}) > 1 else None})
    sources = list({row["document"]["id"]: row["document"] for row in chosen}.values())
    kind_names = " and ".join(sorted({{"Midterm": "mid term", "End Semester": "end semester", "Missed Midterm": "missed mid term"}[item["kind"]] for item in sources}))
    batches = " and ".join(str(year) for year in sorted({item["batch"] for item in sources}))
    headline = f"B.Tech{' ' + programme if programme else ''} {batches} batch, {kind_names} exam{'' if len(listed) == 1 else 's'}"
    lines = [f"{row['day']}{' (' + row['time'] + ')' if row['time'] else ''}: {row['course_code'] + ' ' if row['course_code'] else ''}{row['title']}"
             + (f", {row['room']}" if row["room"] else "") for row in listed]
    scanned = any(item["ocr"] for item in sources)
    pages = {(row["document"]["id"], row["page"]): row for row in chosen}
    citations = [{"document_id": str(row["document"]["id"]), "document_name": row["document"]["title"], "page": row["page"], "section": "Exam schedule",
                  "source_url": row["document"]["source_url"], "excerpt": "; ".join(
                      f"{item['date']:%d/%m/%Y} {item['course']}" for item in chosen
                      if (item["document"]["id"], item["page"]) == key)[:1200]} for key, row in pages.items()]
    return {"answer": "\n".join([headline + ":", *lines]), "headline": headline, "schedule": listed, "abstained": False, "abstention_reason": None,
            "citations": citations, "confidence": "medium" if scanned else "high", "mode": "exam", "suggestions": [],
            "warnings": ["This schedule was read from a scan. Confirm dates on the original page before an exam."] if scanned else []}
