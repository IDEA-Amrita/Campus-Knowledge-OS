"""Splitting question papers. The layouts follow the printed papers of the campus; the questions are made up."""

import pymupdf
import pytest

from app.processing.pyq.boundary_detector import split_paper
from app.processing.pyq.header import papers_in, read_header
from app.processing.pyq.lines import _HOLDS, _POWER, Line, PaperPages, _whole, read_lines
from app.processing.pyq.pipeline import _drop_impossible
from app.processing.pyq.topic_tagger import Unit, tag
from app.services.pyq_service import _nothing, _plain, is_doubtful
from app.services.quick_plan import _from_a_course, _papers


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
        ("past questions in deep learning", {"query": "deep learning"}),
        ("dbms previous year questions from 1998", {"query": "dbms", "paper_year": 1998}),
        ("engineering physics - a 2022 question paper", {"query": "engineering physics - a", "paper_year": 2022}),
        ("past questions in cyber forensics", {"query": "cyber forensics"}),
        ("dbms 2023 endsem questions", {"query": "dbms", "paper_year": 2023, "exam_type": "end_semester"}),
        ("show me pyqs", {}),
        ("cse end sem question papers for data structures", {"query": "data structures", "programme": "CSE", "exam_type": "end_semester"}),
        ("pyq from unit 3 of dbms", {"query": "dbms", "unit": 3}),
        ("23cse211 end semester 2026 questions", {"query": "23cse211", "paper_year": 2026, "exam_type": "end_semester"}),
        ("dbms mid sem questions", {"query": "dbms", "exam_type": "midterm"}),
        ("who sets the question paper", None),
        ("when is the question paper valuation", None),
    ],
)  # fmt: skip
def test_asking_for_papers(message, expected):
    found = _papers(message)
    assert (found.model_dump(exclude_defaults=True, exclude_none=True) if found else None) == (
        None if expected is None else {"tool": "papers", **expected}
    )


# --- Layouts of the papers in the archive ---


def test_marks_and_labels_in_the_spellings_of_the_archive():
    assert read(
        """Answer all questions
1. Define a relation. [5.0] [C04] [BTL4]
2. Explain joins. [5+5=10] [CO-1].[BTL-2]
3. Explain views. {BTL 4] [COO2] [6]
4. Show it in a sketch(2marks)
5. Explain keys. 5[CO1][BTL1]
6. Compare the two forms. [2.5+2.5] [CO1] [BTL L3]
7. State the rule. [5 x 2=10]"""
    ) == [
        ("1", "Define a relation.", 5, False),
        ("2", "Explain joins.", 10, False),
        ("3", "Explain views.", 6, False),
        ("4", "Show it in a sketch", 2, False),
        ("5", "Explain keys.", 5, False),
        ("6", "Compare the two forms.", 5, False),
        ("7", "State the rule.", 10, False),
    ]


def test_a_decimal_at_the_start_of_a_line_is_not_a_question():
    assert read(
        """1. A machine makes parts with a mean length of
15.2 units. Find the chance of a longer part. [4]
2. Define variance. [2]"""
    ) == [
        ("1", "A machine makes parts with a mean length of 15.2 units. Find the chance of a longer part.", 4, False),
        ("2", "Define variance.", 2, False),
    ]


def test_numbered_rules_before_the_questions_are_left_out():
    assert read(
        """1. Write your roll number on every page.
2. Scientific calculators are permitted.
Answer all questions
1. Define a graph. [2]
2. Define a tree. [3]"""
    ) == [("1", "Define a graph.", 2, False), ("2", "Define a tree.", 3, False)]


@pytest.mark.parametrize(
    ("maximum", "expected"),
    [(18, [("1", 8), ("2", 10)]), (14, [("1", 4), ("2", 10)])],
)
def test_the_printed_maximum_decides_how_marks_are_added_up(maximum, expected):
    # Marks after the steps are the shares of the total in one paper, and come on top of it in another.
    found = read(
        f"""23CSE202 Database Management Systems
Duration: Two hours Maximum: {maximum} Marks
Answer all questions
1. Explain hashing with a table of your own. (4 marks)
Draw the table after each step. [4][CO01][BTL3]
2. Explain sorting. [10][CO02][BTL2]"""
    )
    assert [(number, marks) for number, _, marks, _ in found] == expected


def test_marks_at_the_edge_of_every_page_are_kept():
    page = "{n}. Explain the idea number {word}.\n[5] [CO01] [BTL2]"
    pages = [page.format(n=n, word=word) for n, word in enumerate(("one", "two", "three", "four"), 1)]
    assert [marks for _, _, marks, _ in read(*pages)] == [5, 5, 5, 5]


def test_marks_of_numbered_steps_inside_a_question_are_not_lost():
    assert (
        read(
            """1. Define a key. [5][CO1][BTL2]
2. Define a view. [5][CO1][BTL2]
3. Define a join. [5][CO1][BTL2]
4. Read the story of a shop and answer.
1. Draw the schema. [5][CO3][BTL3]
2. Create the tables. [15][CO3][BTL3]
3. Write queries for these:
a) All customers. [2][CO3][BTL3]
b) All bookings. [3][CO3][BTL3]"""
        )[-1][2]
        == 25
    )


@pytest.mark.parametrize(
    ("printed", "branch"),
    [
        ("Computer Science and Engineering (Cyber Security)", "CYS"),
        ("Computer Science Engineering", "CSE"),
        ("Electrical and Electronic Engineering/Electrical & Computer Engineering", "EEE,ELC"),
        ("Automation And Robotics", "ARE"),
    ],
)
def test_branches_as_the_papers_spell_them(printed, branch):
    header = [
        "B.Tech End Semester Examinations May 2026",
        "Second Semester",
        printed,
        "23MAT999 LINEAR ALGEBRA AND MORE",
    ]
    found = read_header(header)
    assert (found["branch"], found["subject_name"]) == (branch, "Linear Algebra and More")


def test_older_spellings_of_marks():
    assert [
        marks
        for _, _, marks, _ in read(
            """Answer all questions
1. Solve the first equation. [4] [CO01][BTL Level 1]
2. Prove the second claim. [CO-2][BL-2](2-Marks)
3. Find the third residue of a very long number. [CO-1][BL-3](4-
Marks)
4. Answer both halves. [8 Marks + 2 Marks ] [ CO3 , BTL3]
5. Minimize the fifth function. 8CO3][BTL2]
6. Tell the sixth story. [6
Marks] [CO02][BTL 3]"""
        )
    ] == [4, 2, 4, 10, 8, 6]


def test_marks_that_hold_for_every_question():
    every = "1. Define a set.\n2. Define a map."
    assert [marks for _, _, marks, _ in read(f"Answer all questions 2*10 = 20Marks\n{every}")] == [10, 10]
    assert [marks for _, _, marks, _ in read(f"Answer all questions (Each question carry three marks)\n{every}")] == [
        3,
        3,
    ]


def test_a_code_with_a_space_in_it():
    found = read_header(
        ["B.Tech Mid-Term Examination- May 2022", "Second Semester", "20MAT 112 Number Theory and Algebra"]
    )
    assert (found["subject_code"], found["subject_name"]) == ("20MAT112", "Number Theory and Algebra")


def test_one_course_under_several_names():
    assert _plain("Database Management System") == _plain("DATABASE MANAGEMENT SYSTEMS")
    assert _plain("Database Systems and Programming") != _plain("Database Management Systems")


def test_a_reply_without_questions_names_only_close_courses():
    many = [(f"23CSE{n}", f"Course Number {n}", 1) for n in range(300, 330)]
    said = _nothing("Nothing", [*many, ("23CCE201", "Data Structures", 2)], "data structures").missing
    assert said == "Nothing. I have papers of 31 courses, such as Data Structures"
    assert (
        _nothing("Nothing", many[:2], "x").missing == "Nothing. I have papers of Course Number 300, Course Number 301"
    )


def test_impossible_marks_are_dropped():
    def after(maximum, *marks):
        questions = [{"marks": value, "is_or_alternative": False} for value in marks]
        _drop_impossible(questions, sum(filter(None, marks)), maximum)
        return [question["marks"] for question in questions]

    assert after(100, 123, 10) == [None, 10]
    assert after(50, 40, 10) == [40, 10]  # A lab paper can have one large question.
    assert after(None, 123) == [123]


def test_questions_that_lost_a_formula_are_named():
    assert is_doubtful("Minimize the function in the interval .")
    assert is_doubtful("Let f(x) = x^2 on the plane.")
    assert not is_doubtful("Explain two phase locking. Which problem is it a part of?")


def test_more_spellings_of_marks_and_labels():
    marks = [
        question[2]
        for question in read(
            """Answer all questions
1. Define wellness. [2M:CO01:BTL2]
2. Describe a stack. [7] [CO 02 03] [BTL 3 and 4]
3. State the law. [3 marks] [CO1] [BTL: 1;2 & 3]
4. Explain views. [4 Marks][CO01][[BTL3]
5. Discuss the ledger. 10 Marks(CO1)(BTL-3)
6. Find the slope. [4M,1M,3M][CO 02][BTL 4]
7. Write a note on roads. 05 CO01 BTL1
8. Name the parts of an engine. [7\u00bd] [CO01] [BTL2]
9. Write about proteins. [1] [CO03][2]
10. Compare the pumps. [2+4*2] [CO02][BTL6]
11. Explain the clock. [CO01][BTL2]5 Marks]
12. Answer the following. (2.5 Marks each, Total 10 Marks) [CO3 - BTL2]
13. Explain the valve. 5 CO04 2"""
        )
    ]
    assert marks == [2, 7, 3, 4, 10, 8, 5, 8, 1, 10, 5, 10, 5]


def test_letters_glued_to_the_number_are_parts_of_one_question():
    assert [
        question[:3]
        for question in read(
            """Answer all questions
1a. Define a signal. [4] [CO1]
1b. Define a system. [6] [CO1]
2a) Define noise. [3] [CO1]
2b) Define gain. [7] [CO1]
3. Define power. [5] [CO1]"""
        )
    ] == [
        ("1a", "Define a signal.", 4),
        ("1b", "Define a system.", 6),
        ("2a", "Define noise.", 3),
        ("2b", "Define gain.", 7),
        ("3", "Define power.", 5),
    ]


def test_marks_printed_for_a_whole_part():
    marks = [
        question[2]
        for question in read(
            """I Multiple choice questions: (4 Marks)
1. Pick a stack.
2. Pick a queue.
3. Pick a tree.
4. Pick a graph.
Part B (2 \uf0b4 8 = 16 marks)
5. Explain sorting in detail.
6. explain hashing in detail."""
        )
    ]
    assert marks == [1, 1, 1, 1, 8, 8]


def test_a_question_that_goes_on_over_the_page_keeps_both_parts():
    pages = PaperPages(heights=[800, 800])
    for page, top, text in (
        (1, 700, "1. Explain the pumping lemma for regular languages"),
        (2, 60, "and use it to show that this language is not regular. [10]"),
        (2, 200, "2. Define a regular grammar. [2]"),
    ):
        pages.lines.append(Line(text, page, (60, top, 500, top + 12), None))
    [first, second], _ = split_paper(pages)
    assert first["marks"] == 10 and [part["page"] for part in first["bbox"]["rest"]] == [2]
    assert first["bbox"]["rest"][0]["y1"] < 200 and "rest" not in second["bbox"]


def test_halves_of_a_letter_can_be_stored():
    assert _whole("\ud835\udc65 = 1") == "\U0001d465 = 1"
    _whole("\ud835 = 1").encode()


def test_a_language_paper_is_read_in_its_own_letters():
    pages = PaperPages()
    pages.lines = [
        Line(text, 1)
        for text in (
            "23Hindi 230-Set 1",
            "Duration: 3 hours Maximum marks: 100",
            "I. \u092a\u094d\u0930\u0936\u094d\u0928 [CO01 BTL 3]2x2=4",
            "1. \u092d\u093e\u0937\u093e \u0915\u094d\u092f\u093e \u0939\u0948?",
            "2. \u0915\u092b\u0928 \u0915\u094d\u092f\u093e \u0939\u0948?",
        )
    ]
    questions, header = split_paper(pages)
    assert [question["marks"] for question in questions] == [2, 2]
    facts = read_header(header)
    assert (facts["subject_code"], facts["subject_name"]) == ("23HIN230", "Hindi")


def test_the_table_of_marks_is_no_figure_of_the_last_question():
    pages = PaperPages(heights=[800], figures={1: [(60, 330, 500, 480)]})
    for top, text in (
        (100, "1. Define a stack. [5]"),
        (200, "2. Define a queue. [5]"),
        (300, "Course Outcome /Bloom's Taxonomy Level (BTL) Mark Distribution Table"),
        (320, "CO Marks BTL Marks"),
    ):
        pages.lines.append(Line(text, 1, (60, top, 500, top + 12), None))
    [_, last], _ = split_paper(pages)
    assert last["has_diagram"] is False and last["bbox"]["y1"] < 230


def test_symbols_of_an_own_font_are_doubtful():
    assert is_doubtful("Minimize the function f ( x ) \uf03d 10 \uf02b x")
    assert not is_doubtful("Realize a 16X1 multiplexer using only 4X1 multiplexers.")


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("unit 2 questions from dbms", {"unit": 2, "course": "dbms"}),
        ("give me unit iv qns of digital electronics", {"unit": 4, "course": "digital electronics"}),
        ("10 mark questions from machine learning", {"marks": 10, "course": "machine learning"}),
        ("important topics for daa midsem", {"about": "important_topics", "course": "daa", "exam_type": "midterm"}),
        ("i want qns from transaction in dbms", {"query": "transaction in dbms"}),
        ("most repeated pyqs in dbms", {"about": "important_topics", "course": "dbms"}),
        ("questions on deadlocks in operating systems", {"query": "deadlocks in operating systems"}),
        ("questions on deadlocks", None),
        ("10 mark questions from unit 2 dbms", {"marks": 10, "unit": 2, "course": "dbms"}),
        ("10 mark questions from unit 2 of os", {"marks": 10, "unit": 2, "course": "os"}),
        ("10 mark questions from unit 2", None),
        ("give me practice questions on dbms", None),
        ("important topics for tomorrow", None),
        ("i want questions from that topic", None),
        ("unit 2 questions from dbms with answers", None),
        ("important questions for my exam", None),
    ],
)
def test_past_questions_of_a_course_need_no_model(message, expected):
    found = _from_a_course(message)
    assert (found and found.model_dump(exclude_defaults=True, exclude={"tool"})) == expected
