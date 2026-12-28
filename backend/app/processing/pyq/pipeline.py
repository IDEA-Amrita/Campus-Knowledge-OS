"""Reads one question paper into its header and questions."""

from pathlib import Path
from typing import Any

from app.processing.common.pdf_reader import ExtractionError
from app.processing.pyq.boundary_detector import printed_maximum, split_paper
from app.processing.pyq.header import papers_in, read_header
from app.processing.pyq.lines import read_lines

FACTS = ("subject_code", "subject_name", "branch", "academic_year", "exam_type", "semester", "regulation_year")


def _drop_impossible(questions: list[dict[str, Any]], counted: float, maximum: int | None) -> None:
    """A question worth more than half of a paper that doesn't add up was misread, so its marks go."""
    if maximum and counted != maximum:
        for question in questions:
            if question["marks"] and 2 * question["marks"] > maximum:
                question["marks"] = None


def read_paper(
    path: Path, mime_type: str, hints: str, given: dict[str, Any], ocr_pages: int
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], str]:
    """The paper, its questions, a report, and all of its text. Facts given by a person win over printed ones."""
    pages = read_lines(path, mime_type, ocr_pages)
    printed: dict[int, str] = {}
    for line in pages.lines:
        printed[line.page] = f"{printed.get(line.page, '')}{line.text}\n"
    if (count := papers_in(list(printed.values()))) > 1:
        raise ExtractionError(f"This file holds {count} papers. Add each of them as its own file")
    questions, header = split_paper(pages)
    if not questions and not pages.ocr_pages and not mime_type.startswith("text/") and ocr_pages:
        pages = read_lines(path, mime_type, ocr_pages, by_sight=True)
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
    maximum = printed_maximum(pages.lines)
    exact = [(question.pop("exact_marks") or 0, question["is_or_alternative"]) for question in questions]
    counted = sum(marks for marks, choice in exact if not choice)
    _drop_impossible(questions, counted, maximum)
    report = {
        "pages": max(len(pages.heights), 1),
        "ocr_pages": pages.ocr_pages,
        "unreadable_pages": pages.unreadable_pages,
        "questions": len(questions),
        "without_marks": sum(question["marks"] is None for question in questions),
        # When these two differ, some marks were misread, or the paper itself doesn't add up.
        "marks_found": int(counted) if counted == int(counted) else counted,
        "marks_printed": maximum,
    }
    return paper, questions, report, "\n".join(line.text for line in pages.lines)
