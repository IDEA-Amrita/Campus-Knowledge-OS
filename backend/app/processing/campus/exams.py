"""Exam dates from schedules whose rows read "Date & Day: 17.08.2026 Monday Slot 3 | CSE: 23CSE201 Name"."""

import re
from datetime import date

TITLE = re.compile(
    r"Schedule (?P<year>\d{4}-\d{4}) · (?P<batch>\d{4}) Admissions · (?P<degree>B\.Tech) · "
    r"(?P<type>Midterm|End Semester|Missed Midterm)$"
)
_DATE = re.compile(r"(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(20\d{2})")
_SLOT_TIME = re.compile(
    r"Slot\s*-?\s*(\d)\s*:\s*(\d{1,2}[:.]\d{2}\s*[AP]M)\s*to\s*(\d{1,2}[:.]\d{2}\s*[AP]M)", re.IGNORECASE
)
_HALVES = {"FN": "Forenoon", "AN": "Afternoon"}


def parse_exam_schedule(pages: list[str], title: str, scanned: set[int] | None = None) -> list[dict]:
    """Empty unless the title names one batch, one degree and one exam, so a row can't be tied to the wrong one."""
    if (about := TITLE.search(title)) is None:
        return []
    times = {slot: f"{start} to {end}" for page in pages for slot, start, end in _SLOT_TIME.findall(page)}
    shared = {
        "academic_year": about["year"],
        "batch_year": int(about["batch"]),
        "degree": about["degree"],
        "exam_type": about["type"].lower().replace(" ", "_"),
    }
    rows, seen = [], set()
    for number, page in enumerate(pages, 1):
        for line in page.splitlines():
            head, *cells = line.split(" | ")
            found = _DATE.search(head)
            if found is None or not head.startswith("Date") or line in seen:
                continue
            seen.add(line)
            try:
                day = date(int(found[3]), int(found[2]), int(found[1]))
            except ValueError:
                continue
            session = ""
            if slot := re.search(r"\bslot\s*-?\s*(\d)", head, re.IGNORECASE):
                session = f"Slot {slot[1]}" + (f", {times[slot[1]]}" if slot[1] in times else "")
            elif half := re.search(r"\b(FN|AN)(?:\s*/\s*(FN|AN))?\b", head):
                session = " or ".join(_HALVES[part] for part in half.groups() if part)
            for cell in cells:
                labels, separator, course = cell.partition(":")
                # A scan can garble the code, so any course number is enough to keep the exam.
                if separator and re.search(r"\d{2}", course):
                    programmes = sorted({label.strip().upper() for label in labels.split("/")})
                    row = {"exam_date": day, "session": session, "programmes": programmes, "course": course.strip()}
                    rows.append({**shared, **row, "page_number": number, "from_scan": number in (scanned or set())})
    return rows
