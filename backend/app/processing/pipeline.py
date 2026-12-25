"""Reads one file into records and passages. Runs in its own process: the PDF library is not thread safe."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.processing.campus.exams import parse_exam_schedule
from app.processing.campus.timetable import Week, advisors, describe_timetable, parse_week
from app.processing.common.pdf_reader import ExtractionError, extract_document
from app.processing.curriculum.chunker import chunk_pages
from app.processing.curriculum.parser import OTHER_BRANCHES, parse_curriculum

# The embedding model reads about 2,000 characters; a little less leaves room for the title.
PASSAGE_CHARACTERS = 1700
_ROLL_NUMBER = re.compile(r"\b(?:CB|CH|AM|BL|AV|NC)[. ]?[A-Z]{2}[. ]?[UPDI]\d[A-Z]{2,5}\d{4,6}\b", re.IGNORECASE)
# A guide may show one as an example. A list of them is personal data.
MAX_ROLL_NUMBERS = 4
_COHORT = re.compile(r"^(\S+) (\S+) (\S+)$")


def is_lab(title: str) -> bool:
    """A discussion hour or tutorial can be held in a lab room without being a lab class."""
    found = re.search(r"\blab(?:oratory)?\b", title, re.IGNORECASE)
    return bool(found) and not re.search(r"\b(?:discussion|tutorial|occupied)\b", title, re.IGNORECASE)


@dataclass
class Parsed:
    page_count: int
    chunks: list[dict[str, Any]]
    courses: list[dict[str, Any]] = field(default_factory=list)
    classes: list[dict[str, Any]] = field(default_factory=list)
    exams: list[dict[str, Any]] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)


def _plain(number: float) -> str:
    return f"{number:g}"


def describe_course(course: dict[str, Any], programme: str) -> str:
    """One readable line. Unknown values are left out instead of guessed."""
    parts = [f"{course['course_code']} {course['course_name']}", programme]
    if course["semester"]:
        parts.append(f"semester {course['semester']}")
    if course["elective_group_id"]:
        parts.append(course["elective_group_id"])
    if course["lecture_hours"] is not None:
        hours = "-".join(str(course[key]) for key in ("lecture_hours", "tutorial_hours", "practical_hours"))
        parts.append(f"L-T-P {hours}")
    if course["credits"] is not None:
        parts.append(f"{_plain(course['credits'])} credits")
    if course["prerequisites_raw"]:
        parts.append(f"prerequisites: {course['prerequisites_raw']}")
    return "; ".join(parts)


def _anomaly(course: dict[str, Any]) -> bool:
    values = [course[key] for key in ("lecture_hours", "tutorial_hours", "practical_hours", "credits")]
    if any(value is None for value in values):
        return False
    lecture, tutorial, practical, credits = values
    return credits not in {lecture + tutorial + practical // 2, lecture + tutorial + (practical + 1) // 2}


def _words(text: str) -> str:
    return re.sub(r"\W+", " ", text).lower().strip()


def _repeats(passage: str, units_text: str) -> bool:
    """Whether a page passage says little beyond the units, which are kept with their course's name."""
    lines = [_words(line) for line in passage.splitlines()]
    repeated = sum(len(line) for line in lines if len(line) >= 8 and line in units_text)
    return repeated >= 0.8 * sum(map(len, lines))


def _curriculum(rows: list[str], tables: list[Any], programme: str) -> tuple[list[dict], list[dict], int]:
    parsed = parse_curriculum(rows, tables)
    courses, chunks, groups = [], [], defaultdict(list)
    for course in parsed.courses.values():
        units = course.pop("units")
        group = course["elective_group_id"]
        # Electives offered to other branches are open electives for the students who take them.
        course["course_type"] = course["course_type"] or ("NPE" if group == OTHER_BRANCHES else "core")
        course["ltpc_anomaly"] = _anomaly(course)
        courses.append(course)
        code, name = course["course_code"], course["course_name"]
        chunks.append(
            {
                "content": describe_course(course, programme),
                "chunk_type": "course_summary",
                "page_number": course["source_page"],
                "section": f"{code} {name}",
                "metadata": {"course_code": code},
            }
        )
        if group:
            groups[group].append(course)
        for unit in units:
            heading = f"Unit {unit['unit_number']}" + (f": {unit['title']}" if unit["title"] else "")
            chunks.append(
                {
                    "content": f"{code} {name} ({programme})\n{heading}\n{unit['content']}".strip(),
                    "chunk_type": "syllabus_unit",
                    "page_number": unit["source_page"],
                    "section": f"{code} {name}, {heading}"[:255],
                    "metadata": {"course_code": code, "unit_number": unit["unit_number"]},
                }
            )
    for group, members in groups.items():
        listed = "; ".join(f"{course['course_code']} {course['course_name']}" for course in members)
        chunks.append(
            {
                "content": f"{group} in {programme}: {listed}",
                "chunk_type": "elective_group_summary",
                "page_number": members[0]["source_page"],
                "section": group,
                "metadata": {},
            }
        )
    units_text = _words(" ".join(chunk["content"] for chunk in chunks if chunk["chunk_type"] == "syllabus_unit"))
    for chunk in chunk_pages(rows, PASSAGE_CHARACTERS):
        if _repeats(chunk["content"], units_text):
            continue
        chunks.append(
            {
                "content": f"{programme}\n{chunk['content']}",
                "chunk_type": "general",
                "page_number": chunk["page_number"],
                "section": (chunk["section"] or "")[:255] or None,
                "metadata": {},
            }
        )
    return courses, chunks, parsed.skipped_rows


def _classes(entries: list[dict], metadata: dict[str, Any]) -> list[dict]:
    cohort = _COHORT.match(metadata.get("cohort") or "")
    if cohort is None or not metadata.get("semester"):
        return []
    shared = {
        "degree": cohort[1],
        "department_code": metadata.get("department_code") or cohort[2],
        "section": cohort[3],
        "semester": metadata["semester"],
        "academic_year": metadata.get("academic_year"),
    }
    return [{**entry, **shared, "is_lab": is_lab(entry["title"])} for entry in entries]


def parse_file(
    path: Path, mime_type: str, doc_type: str, title: str, metadata: dict[str, Any], ocr_pages: int
) -> Parsed:
    curriculum, timetable = doc_type == "curriculum", metadata.get("category") == "timetables"
    document = extract_document(
        path, mime_type, with_tables=curriculum, with_layout=not curriculum, ocr_max_pages=ocr_pages
    )
    if len(set(_ROLL_NUMBER.findall(" ".join(document.pages)))) > MAX_ROLL_NUMBERS:
        raise ExtractionError("The file lists student roll numbers, so it was not added")
    report = {
        "ocr_pages": document.ocr_pages,
        "unreadable_pages": document.unreadable_pages,
    }
    if curriculum:
        programme = f"{title}, {metadata['regulation_year']} regulation"
        courses, chunks, skipped = _curriculum(document.rows, document.tables, programme)
        report |= {"courses": len(courses), "skipped_rows": skipped}
        return Parsed(len(document.pages), chunks, courses=courses, report=report)

    week = parse_week(document.layout_tables, document.layout_table_pages) if timetable else Week()
    entries = week.entries
    if entries:
        report |= {"slots": week.slots, "advisors": advisors(document.layout_tables, "\n".join(document.pages))}
    pages = [describe_timetable(entries, document.layout_tables)] if entries else document.layout
    chunks = [
        {
            "content": f"{title}\n{chunk['content']}",
            "page_number": chunk["page_number"],
            "section": (chunk["section"] or "")[:255] or None,
        }
        for chunk in chunk_pages(pages, PASSAGE_CHARACTERS)
    ]
    classes = _classes(entries, metadata)
    exams = parse_exam_schedule(document.layout, title, set(document.ocr_pages))
    report |= {"classes": len(classes), "exams": len(exams)}
    return Parsed(len(document.pages), chunks, classes=classes, exams=exams, report=report)
