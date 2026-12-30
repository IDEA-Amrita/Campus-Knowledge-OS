"""Reads one file into records and passages. Runs in its own process: the PDF library is not thread safe."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.processing.campus.advisors import read_advisors
from app.processing.campus.calendar import describe_calendar, read_calendar
from app.processing.campus.exams import parse_exam_schedule
from app.processing.campus.timetable import Week, advisors, describe_timetable, parse_week
from app.processing.common.pdf_reader import ExtractionError, extract_document
from app.processing.curriculum.chunker import chunk_pages
from app.processing.curriculum.parser import OTHER_BRANCHES, ParsedCurriculum, parse_curriculum
from app.processing.curriculum.syllabus import NO_PREREQUISITES, CourseText, prerequisites, read_syllabus
from app.processing.notices.metadata_extractor import read_notice
from app.processing.pyq.pipeline import read_paper

# The embedding model reads about 2,000 characters; a little less leaves room for the title.
PASSAGE_CHARACTERS = 1700
_ROLL_NUMBER = re.compile(r"\b(?:CB|CH|AM|BL|AV|NC)[. ]?[A-Z]{2}[. ]?[UPDI]\d[A-Z]{2,5}\d{4,6}\b", re.IGNORECASE)
# A guide may show one as an example. A list of them is personal data.
MAX_ROLL_NUMBERS = 4
_COHORT = re.compile(r"^(\S+) (\S+) (\S+)$")


def is_lab(entry: dict[str, Any]) -> bool:
    """A discussion hour or a lecture can be held in a lab room without being a lab class. Labs take longer."""
    if re.search(r"\b(?:discussion|tutorial|occupied)\b", entry["title"], re.IGNORECASE):
        return False
    lab = re.compile(r"\blab(?:oratory)?\b", re.IGNORECASE)
    minutes = (
        (entry["ends_at"].hour - entry["starts_at"].hour) * 60 + entry["ends_at"].minute - entry["starts_at"].minute
    )
    return bool(lab.search(entry["title"]) or (lab.search(entry["room"] or "") and minutes >= 100))


@dataclass
class Parsed:
    page_count: int
    chunks: list[dict[str, Any]]
    courses: list[dict[str, Any]] = field(default_factory=list)
    classes: list[dict[str, Any]] = field(default_factory=list)
    exams: list[dict[str, Any]] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)
    notice: dict[str, Any] | None = None
    pages: list[str] = field(default_factory=list)
    paper: dict[str, Any] | None = None
    questions: list[dict[str, Any]] = field(default_factory=list)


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


# The parts of a course description that are kept as passages. CO-PO tables hold only numbers.
PARTS = {
    "unit": "Unit",
    "syllabus": "Syllabus",
    "intro": "About the course",
    "objectives": "Course objectives",
    "outcomes": "Course outcomes",
    "skills": "Skills",
    "prerequisites": "Prerequisites",
    "textbooks": "Textbooks",
    "references": "Reference books",
    "books": "Textbooks and references",
    "evaluation": "Evaluation pattern",
}


def _course_passages(text: CourseText, programme: str) -> list[dict]:
    """Every passage names its course and the page it stands on."""
    chunks = []
    for section in text.sections:
        if section.part not in PARTS or not (section.lines or section.title):
            continue
        heading = PARTS[section.part]
        if section.unit is not None:
            heading = f"Unit {section.unit}" + (f": {section.title}" if section.title else "")
        pages: dict[int, list[str]] = {}
        for page, line in section.lines:
            pages.setdefault(page, []).append(line)
        for page, lines in (pages or {text.page: []}).items():
            for start, body in enumerate(_split("\n".join(lines))):
                chunks.append(
                    {
                        "content": f"{text.code} {text.name} ({programme})\n{heading[:500]}\n{body}".strip(),
                        "chunk_type": "syllabus_unit" if section.part in ("unit", "syllabus") else "general",
                        "page_number": page,
                        "section": f"{text.code} {text.name}, {heading}"[:255],
                        "metadata": {
                            "course_code": text.code,
                            "part": section.part,
                            "order": len(chunks),
                            "continues": start > 0,
                            **({"unit_number": section.unit} if section.unit is not None else {}),
                        },
                    }
                )
    return chunks


def _split(body: str) -> list[str]:
    parts = [""]
    for line in body.splitlines():
        if parts[-1] and len(parts[-1]) + len(line) > PASSAGE_CHARACTERS:
            parts.append("")
        parts[-1] = f"{parts[-1]}\n{line}".strip()
    return parts


_OPTIONAL = re.compile(r"Live-in-Labs|\bexit[ -]option", re.I)


def _semesters(parsed: ParsedCurriculum) -> dict[int, dict[str, Any]]:
    """Keeps a printed total only when the rows that were read add up to it, so a misread total is never stated."""
    kept = {}
    for number, about in parsed.semesters.items():
        choices = {code for row in about["others"] for code in row.get("codes", []) if not row.get("again")}
        rows = [course for course in parsed.courses.values() if course["semester"] == number]
        listed = [course for course in rows if course["course_code"] not in choices]
        credits = sum(course["credits"] or 0 for course in listed) + sum(row["credits"] for row in about["others"])
        optional = sum(course["credits"] or 0 for course in listed if _OPTIONAL.search(course["course_name"]))
        printed = about["total"].split("+")[0] if about["total"] else ""
        # "21/24" are the totals without and with a course that the student may leave out.
        sums = (credits, credits - optional)
        total = next((int(one) for one in printed.split("/") if one and int(one) in sums), None)
        # What the page prints is worth saying when it doesn't fit, because some rows are choices or one is missing.
        kept[number] = {**about, "total": total, "printed": None if total else printed or None}
    return kept


def _curriculum(rows: list[str], tables: list[Any], programme: str) -> tuple[list[dict], list[dict], dict[str, Any]]:
    parsed = parse_curriculum(rows, tables)
    syllabus = read_syllabus(rows, {code: course["course_name"] for code, course in parsed.courses.items()})
    courses, chunks, groups = [], [], defaultdict(list)
    for code, course in parsed.courses.items():
        text = syllabus.courses.get(code)
        course |= prerequisites(text) if text else NO_PREREQUISITES
        group = course["elective_group_id"]
        # Electives offered to other branches are open electives for the students who take them.
        course["course_type"] = course["course_type"] or ("NPE" if group == OTHER_BRANCHES else "core")
        course["ltpc_anomaly"] = _anomaly(course)
        courses.append(course)
        chunks.append(
            {
                "content": describe_course(course, programme),
                "chunk_type": "course_summary",
                "page_number": course["source_page"],
                "section": f"{code} {course['course_name']}",
                "metadata": {"course_code": code},
            }
        )
        if group:
            groups[group].append(course)
    for text in syllabus.courses.values():
        chunks += _course_passages(text, programme)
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
    for chunk in chunk_pages(syllabus.rest, PASSAGE_CHARACTERS):
        chunks.append(
            {
                "content": f"{programme}\n{chunk['content']}",
                "chunk_type": "general",
                "page_number": chunk["page_number"],
                "section": (chunk["section"] or "")[:255] or None,
                "metadata": {},
            }
        )
    report = {
        "courses": len(courses),
        "described": len(syllabus.courses),
        "skipped_rows": parsed.skipped_rows,
        "semesters": _semesters(parsed),
    }
    return courses, chunks, report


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
    return [{**entry, **shared, "is_lab": is_lab(entry)} for entry in entries]


def _refuse_roll_numbers(text: str) -> None:
    if len(set(_ROLL_NUMBER.findall(text))) > MAX_ROLL_NUMBERS:
        raise ExtractionError("The file lists student roll numbers, so it was not added")


def parse_file(
    path: Path, mime_type: str, doc_type: str, title: str, metadata: dict[str, Any], ocr_pages: int
) -> Parsed:
    if doc_type == "pyq":
        hints = f"{title} {metadata.get('collection') or ''}"
        paper, questions, report, text = read_paper(path, mime_type, hints, metadata, ocr_pages)
        _refuse_roll_numbers(text)
        # The course name in front keeps questions on the same topic of different courses apart.
        passages = [{"content": f"{paper['subject_name']}: {question['question_text']}"} for question in questions]
        return Parsed(report.pop("pages"), passages, report=report, paper=paper, questions=questions)

    curriculum, timetable = doc_type == "curriculum", metadata.get("category") == "timetables"
    document = extract_document(
        path, mime_type, with_tables=curriculum, with_layout=not curriculum, ocr_max_pages=ocr_pages
    )
    _refuse_roll_numbers(" ".join(document.pages))
    report = {
        "ocr_pages": document.ocr_pages,
        "unreadable_pages": document.unreadable_pages,
    }
    if curriculum:
        programme = f"{title}, {metadata['regulation_year']} regulation"
        courses, chunks, counts = _curriculum(document.rows, document.tables, programme)
        return Parsed(len(document.pages), chunks, courses=courses, report=report | counts)

    if doc_type == "notice":
        layout = [page or plain for page, plain in zip(document.layout, document.pages, strict=True)]
        passages = [
            {
                "content": chunk["content"],
                "page_number": chunk["page_number"],
                "section": (chunk["section"] or "")[:255] or None,
            }
            for chunk in chunk_pages(layout, PASSAGE_CHARACTERS)
        ]
        # Notices are printed as labelled rows here, which a language model reads better than loose cells.
        facts = read_notice(document.pages, layout)
        return Parsed(len(document.pages), passages, report=report, notice=facts, pages=layout)

    week = parse_week(document.layout_tables, document.layout_table_pages) if timetable else Week()
    entries = week.entries
    if entries:
        report |= {"slots": week.slots, "advisors": advisors(document.layout_tables, "\n".join(document.pages))}
    pages = [describe_timetable(entries, document.layout_tables)] if entries else document.layout
    if listed_advisors := read_advisors(document.layout_tables, document.layout_table_pages):
        report["class_advisors"] = listed_advisors
    if metadata.get("category") == "academic_calendar":
        days = read_calendar(document.layout_tables, document.layout_table_pages)
        if not days:
            raise ExtractionError("No calendar table could be read in this file")
        report["calendar"], pages = days, describe_calendar(days, len(document.pages))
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
