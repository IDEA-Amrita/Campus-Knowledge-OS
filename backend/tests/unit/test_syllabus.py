"""Which course a piece of the syllabus belongs to. Layouts are copied from published curricula."""

import pytest

from app.processing.curriculum.parser import parse_curriculum
from app.processing.curriculum.syllabus import NONE_STATED, prerequisites, read_syllabus
from app.processing.pipeline import _curriculum
from app.services.lookup_service import _items

KNOWN = {
    "19CSE201": "Advanced Programming",
    "23CHY241": "Electrochemical Energy Systems and Processes",
    "23PHY241": "Electrical Engineering Materials",
    "24CHY301": "Batteries and Fuel Cells",
    "22ADM111": "Glimpses of Glorious India",
}
PROGRAMMING = (
    "19CSE201 ADVANCED PROGRAMMING L-T-P-C: 2-0-3-3\nPre-Requisite(s): 19CSE100 Problem Solving\n"
    "Course Outcomes\nCO1: Write programs\nUnit 1 Foundations\nPointers and structures.\nUnit II\nLinked lists.\n"
    "Textbook(s)\nKernighan B W, Ritchie D M. The C Programming Language. 1988.\nReference(s)\nAnother book.\n"
    "Evaluation Pattern: 70:30\nMidterm 20"
)


def parts(text) -> dict:
    return {(part.part, part.unit): [line for _, line in part.lines] for part in text.sections if part.lines}


def test_every_part_is_kept_with_its_course():
    course = read_syllabus(["SEMESTER III\n19CSE201 Advanced Programming 2 0 3 3", PROGRAMMING], KNOWN).courses[
        "19CSE201"
    ]
    found = parts(course)
    assert (course.name, course.page) == ("Advanced Programming", 2)
    assert found["unit", 1] == ["Pointers and structures."]
    assert found["unit", 2] == ["Linked lists."]
    assert found["textbooks", None] == ["Kernighan B W, Ritchie D M. The C Programming Language. 1988."]
    assert found["references", None] == ["Another book."]
    assert found["evaluation", None] == ["70:30", "Midterm 20"]


def test_running_headers_and_page_numbers_stay_out():
    pages = ["19CSE201 Advanced Programming 2-0-3-3\nUnit 1 Basics\nPointers.", "More on pointers.", "Even more."]
    pages = [f"University Curriculum 2019\n{body}\nPage {number} of 3" for number, body in enumerate(pages, 1)]
    unit = read_syllabus(pages, KNOWN).courses["19CSE201"].named("unit")[0]
    assert unit.lines == [(1, "Pointers."), (2, "More on pointers."), (3, "Even more.")]


def test_a_course_name_inside_a_sentence_is_no_heading():
    page = (
        "23CHY241 ELECTROCHEMICAL ENERGY SYSTEMS AND PROCESS L-T-P-C: 3-0-0-3\nCourse Outcomes:\n"
        "CO2: Learn the electrochemical principles for the fabrication of industrial\nbatteries and fuel cells\n"
        "Unit 1\nOrigin of potential"
    )
    result = read_syllabus([page], KNOWN)
    assert list(result.courses) == ["23CHY241"]
    assert result.courses["23CHY241"].named("unit")


def test_a_heading_with_the_code_of_another_course_follows_its_name():
    pages = [
        "23CHY241 ELECTROCHEMICAL ENERGY SYSTEMS L-T-P-C: 3-0-0-3\nUnit 1\nBatteries",
        "23CHY241 ELECTRICAL ENGINEERING MATERIALS L-T-P-C: 3-0-0-3\nUnit 1\nConductors",
    ]
    result = read_syllabus(pages, KNOWN)
    assert parts(result.courses["23CHY241"])["unit", 1] == ["Batteries"]
    assert parts(result.courses["23PHY241"])["unit", 1] == ["Conductors"]


def test_a_course_without_a_readable_heading_is_not_given_to_the_one_before():
    page = f"{PROGRAMMING}\nCourse Outcomes\nCO1: Know India\nUnit 1\nFace the Brutes\nTextbook(s)\nIn-house book"
    result = read_syllabus([page], KNOWN)
    assert parts(result.courses["19CSE201"])["unit", 1] == ["Pointers and structures."]
    assert "Face the Brutes" in result.rest[0]


@pytest.mark.parametrize(
    ("printed", "raw", "codes"),
    [
        ("Pre-Requisite(s): 19CSE100 Problem Solving", "19CSE100 Problem Solving", ["19CSE100"]),
        ("Prerequisites\n\u2022 Machine Learning basics\n\u2022 Probability basics", "Machine Learning basics Probability basics", []),
        ("Prerequisite: Nil\nClassification of materials: metals, ceramics, polymers and their types", NONE_STATED, []),
        ("(Pre-requisite: Digital Electronics)", "Digital Electronics", []),
        ("Course Objectives\nTo learn", None, []),
    ],
)  # fmt: skip
def test_prerequisites_in_every_printed_form(printed, raw, codes):
    page = f"19CSE201 Advanced Programming 2-0-3-3\n{printed}\nUnit 1\nPointers."
    found = prerequisites(read_syllabus([page], KNOWN).courses["19CSE201"])
    assert (found["prerequisites_raw"], found["prerequisites"]) == (raw, codes)
    assert found["prerequisites_page"] == (1 if raw else None)


def test_a_semester_keeps_its_elective_slots_and_a_total_that_adds_up():
    page = (
        "Semester V\nCSE 23CSE301 Machine Learning 3-0-2 4 70:30\nENGG Professional Elective I 3-0-0 3\n"
        "ENGG 23LIV390 Live-in Labs I*** [3]-0-0 [3]\nTotal (21L + 2T + 6P = 29hrs) {}"
    )
    for printed, stated in (("7+[3]", 7), ("9", None)):
        report = _curriculum([page.format(printed)], [], "CSE")[2]
        assert report["semesters"][5]["others"][0]["name"] == "Professional Elective I"
        assert report["semesters"][5]["total"] == stated


def test_a_document_that_contradicts_itself_is_noted():
    pages = [
        "SEMESTER V\n23CSE454 Concurrent Programming 3 0 0 3",
        "23CSE454 CONCURRENT PROGRAMMING L-T-P-C: 2-0-2-3\nUnit 1\nThreads",
    ]
    course = parse_curriculum(pages).courses["23CSE454"]
    assert (course["credits"], course["other_load"], course["other_load_page"]) == (3, "2-0-2-3", 2)


def test_book_lists_are_read_with_and_without_numbers():
    assert _items("1. Gerez, Algorithms for VLSI, John\nWiley, 2002.\n2. Sherwani, Physical Design") == [
        "Gerez, Algorithms for VLSI, John Wiley, 2002.",
        "Sherwani, Physical Design",
    ]
    long = "Trevor Hastie, Robert Tibshirani, Jerome Friedman. The Elements of Statistical Learning: Data Mining, and"
    assert _items(f"{long}\nPrediction. Springer.\nTom Mitchell, Machine Learning.") == [
        f"{long} Prediction. Springer.",
        "Tom Mitchell, Machine Learning.",
    ]
