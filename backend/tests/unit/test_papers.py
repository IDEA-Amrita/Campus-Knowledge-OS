"""Splitting question papers. The layouts follow the printed papers of the campus; the questions are made up."""

import pymupdf
import pytest

from app.processing.pyq.boundary_detector import split_paper
from app.processing.pyq.header import papers_in, read_header
from app.processing.pyq.lines import _HOLDS, _POWER, Line, PaperPages, read_lines
from app.processing.pyq.topic_tagger import Unit, tag
from app.services.quick_plan import _papers


def paper(text: str, *later: str) -> PaperPages:
    pages = [text, *later]
    return PaperPages([Line(line, n) for n, page in enumerate(pages, 1) for line in page.splitlines() if line.strip()])


def read(text: str, *later: str) -> list[tuple]:
    return [
        (f"{q['question_number']}{q['sub_question'] or ''}", q["question_text"], q["marks"], q["is_or_alternative"])
        for q in split_paper(paper(text, *later))[0]
    ]


def test_parts_with_their_own_marks_and_an_or():
    assert read(
        """B.Tech Degree Examinations December 2014
PART - A (3 x 2 = 6 marks)
1. Define a pointer.
2. What is a deadlock?
3. List two page
replacement policies.
PART - B (2 x 16 = 32 marks)
4. a) Explain paging with a neat sketch.
(OR)
b) Explain segmentation.
5. a) (i) Compare threads and processes. (8)
(ii) Explain context switching. (8)
OR
5. b) Discuss CPU scheduling."""
    ) == [
        ("1", "Define a pointer.", 2, False),
        ("2", "What is a deadlock?", 2, False),
        ("3", "List two page replacement policies.", 2, False),
        ("4a", "Explain paging with a neat sketch.", 16, False),
        ("4b", "Explain segmentation.", 16, True),
        ("5a(i)", "Compare threads and processes.", 8, False),
        ("5a(ii)", "Explain context switching.", 8, False),
        ("5b", "Discuss CPU scheduling.", 16, True),
    ]


def test_course_outcome_labels_are_not_part_of_the_question():
    assert read(
        """1 Define normalization. [CO1] [BTL1] [2]
2 Explain ACID properties. [5] [CO02][BTL2]
Q3. Draw an ER diagram for a library. CO3 BTL4 8
4. Compare L1 and L2 cache. (4+4)"""
    ) == [
        ("1", "Define normalization.", 2, False),
        ("2", "Explain ACID properties.", 5, False),
        ("3", "Draw an ER diagram for a library.", 8, False),
        ("4", "Compare L1 and L2 cache.", 8, False),
    ]


def test_the_layout_of_the_current_papers():
    assert read(
        """23CSE205 Digital Electronics
Answer all questions
1. Convert 9 to binary. [7][CO03][BTL 3]
2. Minimize the function [6][CO04][BLT 1]
f(a, b) = ab + a
3. Convert the flip-flop. [10] [CO4]
a. Give the characteristic
table of it too. [4][CO4][BTL 3]
• 4. Explain counters. [8][CO04] [BTL2]
b)An example of one. [2][CO04]
CO Marks BTL Marks
CO01 4 BTL 1
1 7 8 9
Course Outcome /Bloom's Taxonomy Level (BTL) Mark Distribution Table"""
    ) == [
        ("1", "Convert 9 to binary.", 7, False),
        ("2", "Minimize the function f(a, b) = ab + a", 6, False),
        ("3", "Convert the flip-flop. (a) Give the characteristic table of it too.", 14, False),
        ("4", "Explain counters. b)An example of one.", 10, False),
    ]


def test_a_lab_paper_with_a_table_in_it():
    text = """Rubrics
Q1 Marks Q2 Marks
SET 1
Q1. [10][CO01][BTL3]
Write a program.
Q2. [20][CO03]
Read this table.
3 Despicable Me
4 Moana"""
    assert read(text) == [
        ("1", "Write a program.", 10, False),
        ("2", "Read this table. 3 Despicable Me 4 Moana", 20, False),
    ]


def test_a_lab_paper_that_tells_a_story():
    story = "A library wants to keep its books, its members and everything they borrow in one database."
    text = f"""23CSE202 Database Management Systems
Lab evaluation 1
Set 1
{story}
a) Create a schema diagram. (5 Marks)
b) Answer in SQL. (10 x 1 = 10 Marks)
1. Display all books.
2. Display all members.
(SET-2)
{story.replace("library", "hotel")}
1. Create the tables. [2]
2. Display all rooms. [3]
Evaluation Scheme
Correct 5"""
    found = read(text)
    assert [(number, marks) for number, _, marks, _ in found] == [("Set 1", 15), ("Set 2", 5)]
    assert found[0][1].endswith("Display all members.") and found[1][1].endswith("Display all rooms. [3]")
    assert read_header(split_paper(paper(text))[1])["exam_type"] == "lab_evaluation"


def test_papers_bound_together_are_noticed():
    first = "Amrita Vishwa Vidyapeetham\nB.Tech. Degree Examinations - Dec 2014\nCSE340 Database Management Systems"
    assert papers_in([first, "11. A question of 2013", first]) == 1
    assert papers_in([first, first.replace("2014", "2015")]) == 2


def test_options_and_lists_stay_in_one_question():
    assert read(
        """1. Which structure is first in, first out?
a) Stack
b) Queue
c) Tree [1]
2. Consider these relations and write SQL for
(i) all students
(ii) all courses [6]
3. In 2020 the shop had
40 items.
9. This number is out of order. [4]"""
    ) == [
        ("1", "Which structure is first in, first out? (a) Stack (b) Queue (c) Tree", 1, False),
        ("2", "Consider these relations and write SQL for (i) all students (ii) all courses", 6, False),
        ("3", "In 2020 the shop had 40 items. 9. This number is out of order.", 4, False),
    ]


def test_shared_words_reach_every_part_and_pages_continue():
    assert read(
        "1. For the schedule S:\na) Draw the precedence graph. [4]", "Page 2 of 2\nb) Is it\nserializable? [6]"
    ) == [
        ("1a", "For the schedule S: Draw the precedence graph.", 4, False),
        ("1b", "For the schedule S: Is it serializable?", 6, False),
    ]


def test_numbered_instructions_are_not_questions():
    text = """1. Answer all questions.
2. Calculators are permitted.
1. State Ohm's law. [2]
2. Define power. [2]"""
    assert [question[1] for question in read(text)] == ["State Ohm's law.", "Define power."]


def test_numbers_may_start_again_in_another_part():
    text = "Part A\n1. State Ohm's law. [2]\n2. Define power. [2]\nPart B\n1. Derive the mesh equations. [10]"
    assert [question[0] for question in read(text)] == ["1", "2", "1"]


@pytest.mark.parametrize("separator", ["OR", "(OR)", "( OR )", "- OR -"])
def test_alternative_questions(separator):
    found = read(f"1. Explain trees. [10]\n{separator}\n2. Explain graphs. [10]\n3. Explain heaps. [5]")
    assert [question[3] for question in found] == [False, True, False]


@pytest.mark.parametrize(
    ("header", "hints", "expected"),
    [
        (
            "Amrita Vishwa Vidyapeetham\nB.Tech Degree Examinations \u2013 December 2014\nThird Semester\n"
            "Computer Science and Engineering\nCSE201 Data Structures and Algorithms\n[Time: Three hours Maximum: 100 Marks]",
            "",
            ("CSE201", "Data Structures and Algorithms", "CSE", 2014, "end_semester", 3),
        ),
        (
            "B.Tech. End Semester Examination, May 2023\nSemester VI\n19CSE302 Design and Analysis of Algorithms   Time: 3 hrs",
            "",
            ("19CSE302", "Design and Analysis of Algorithms", None, 2023, "end_semester", 6),
        ),
        (
            "First Assessment\nCourse Code: 15ECE212\nDigital Signal Processing\n(Common to ECE and EEE)",
            "Fourth semester 2017",
            ("15ECE212", "Digital Signal Processing", "ECE,EEE", 2017, "mid_semester", 4),
        ),
        ("Max 100 Marks", "2010NOV_FIRST_CHY100 First semester 2010", ("CHY100", None, None, 2010, None, 1)),
        (
            "B.Tech. Degree Examinations - November 2024\nFirst Semester\nComputer Science and Engineering\n"
            "23EEE104 Introduction to Electrical and Electronics Engineering",
            "",
            ("23EEE104", "Introduction to Electrical and Electronics Engineering", "CSE", 2024, "end_semester", 1),
        ),
        ("Supplementary Examination\n2012 2013", "", (None, None, None, None, "supplementary", None)),
        ("", "", (None, None, None, None, None, None)),
    ],
)
def test_the_header(header, hints, expected):
    assert tuple(read_header(header.splitlines(), hints).values()) == expected


def test_powers_and_indexes_are_kept(tmp_path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y, text, small, shift in ((80, "1. Minimize f = x", "3", -5), (120, "2. Take the point x", "1", 4)):
            page.insert_text((60, y), text, fontsize=12)
            page.insert_text((60 + pymupdf.get_text_length(text, fontsize=12), y + shift), small, fontsize=7)
        page.insert_text((60, 160), "3. An ordinary sentence with 12 words.", fontsize=12)
        pdf.save(tmp_path / "powers.pdf")
    lines = [line.text for line in read_lines(tmp_path / "powers.pdf", "application/pdf", 0).lines]
    assert lines[-1] == "3. An ordinary sentence with 12 words."
    assert _POWER.sub(r"\1^\2", "2x_1 2 + 2x_2 2") == "2x_1^2 + 2x_2^2"
    assert _HOLDS.search("x") and _HOLDS.search("(x+1)") and not _HOLDS.search("\u220f")
    joined = " ".join(lines)
    assert "x^3" in joined and "x_1" in joined, lines


def test_regions_and_figures(tmp_path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y, text, marks in (
            (80, "1. Define a graph.", "[2]"),
            (120, "2. Find the shortest path.", "[8]"),
            (420, "3. Define a tree.", "[2]"),
        ):
            page.insert_text((60, y), text)
            page.insert_text((520, y + 1), marks)
        page.draw_rect(pymupdf.Rect(150, 150, 350, 350))
        page.draw_line((150, 150), (350, 350))
        pdf.new_page().insert_text((60, 80), "4. Define a heap. [2]")
        pdf.save(tmp_path / "paper.pdf")
    found, _ = split_paper(read_lines(tmp_path / "paper.pdf", "application/pdf", 10))
    assert [(q["marks"], q["has_diagram"], q["page_number"]) for q in found] == [
        (2, False, 1), (8, True, 1), (2, False, 1), (2, False, 2),
    ]  # fmt: skip
    second = found[1]["bbox"]
    assert 100 < second["y0"] < 120 and 350 <= second["y1"] < 405 and second["x0"] < 60 and second["x1"] > 530
    assert found[0]["bbox"]["y1"] < second["y0"] + 12


def test_questions_continue_across_pages_and_ignore_inner_lists():
    first = (
        "AMRITA\nB.Tech End Semester Examination, December 2023\nThird Semester\n19CSE201 Advanced Programming\n"
        "Answer all questions\n1. Define a pointer. [2]\n2. Consider these steps:\n1) push\n2) pop\n"
        "and explain a stack. (5 marks)\n3. Compare the following"
    )
    second = (
        "arrays and lists. [10 M]\nOR\n3. Explain trees. [10]\n4. For the graph G:\na) Run BFS. [4]\nb) Run DFS. [6]"
    )
    assert read(first, second) == [
        ("1", "Define a pointer.", 2, False),
        ("2", "Consider these steps: 1) push 2) pop and explain a stack.", 5, False),
        ("3", "Compare the following arrays and lists.", 10, False),
        ("3", "Explain trees.", 10, True),
        ("4a", "For the graph G: Run BFS.", 4, False),
        ("4b", "For the graph G: Run DFS.", 6, False),
    ]


def test_topics_come_from_the_syllabus():
    units = [
        Unit(1, "Relational model \u2013 keys \u2013 normal\nforms, Hash Tables", (1, 0)),
        Unit(2, "Transactions - deadlock handling, two phase\nlocking, keys", (0, 1)),
    ]
    assert tag("Explain deadlock prevention", (0.7, 0.68), units) == (2, "deadlock handling")
    assert tag("Explain collision in a hash table", (0.6, 0.64), units) == (1, "Hash Tables")
    assert tag("Define a key", (0.6, 0.7), units) == (2, "keys")
    assert tag("What is a cursor?", (0.1, 0.99), units) == (2, None)
    assert tag("What is a cursor?", (0.70, 0.71), units) == (None, None)
    assert tag("Explain photosynthesis", (0.3, 0.6), units) == (None, None)
    assert tag("Anything", (1, 0), []) == (None, None)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("dbms 2022 question paper", {"query": "dbms", "paper_year": 2022}),
        ("previous year questions on deadlocks in os", {"query": "deadlocks in os"}),
        ("show me pyqs", {}),
        ("cse end sem question papers for data structures", {"query": "data structures", "programme": "CSE", "exam_type": "end_semester"}),
        ("pyq from unit 3 of dbms", {"query": "dbms", "unit": 3}),
        ("who sets the question paper", None),
        ("when is the question paper valuation", None),
    ],
)  # fmt: skip
def test_asking_for_papers(message, expected):
    found = _papers(message)
    assert (found.model_dump(exclude_defaults=True, exclude_none=True) if found else None) == (
        None if expected is None else {"tool": "papers", **expected}
    )
