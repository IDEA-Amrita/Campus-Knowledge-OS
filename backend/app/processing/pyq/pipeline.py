"""Reads one question paper into its header and questions."""

from pathlib import Path
from typing import Any

from app.processing.common.pdf_reader import ExtractionError
from app.processing.pyq.boundary_detector import split_paper
from app.processing.pyq.header import read_header
from app.processing.pyq.lines import read_lines

FACTS = ("subject_code", "subject_name", "branch", "academic_year", "exam_type", "semester", "regulation_year")


def read_paper(
    path: Path, mime_type: str, hints: str, given: dict[str, Any], ocr_pages: int
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], str]:
    """The paper, its questions, a report, and all of its text. Facts given by a person win over printed ones."""
    pages = read_lines(path, mime_type, ocr_pages)
    questions, header = split_paper(pages)
    if not questions:
        raise ExtractionError("No numbered questions were found")
    paper = read_header(header, hints) | {name: given[name] for name in FACTS if given.get(name)}
    paper["subject_name"] = paper["subject_name"] or paper["subject_code"]
    if not paper["subject_name"]:
        raise ExtractionError("The paper doesn't name its course. Add it again with the course name")
    if not paper["academic_year"]:
        raise ExtractionError("The paper doesn't show its year. Add it again with the year")
    paper["exam_type"] = paper["exam_type"] or "other"
    report = {
        "pages": max(len(pages.heights), 1),
        "ocr_pages": pages.ocr_pages,
        "unreadable_pages": pages.unreadable_pages,
        "questions": len(questions),
        "without_marks": sum(question["marks"] is None for question in questions),
    }
    return paper, questions, report, "\n".join(line.text for line in pages.lines)
