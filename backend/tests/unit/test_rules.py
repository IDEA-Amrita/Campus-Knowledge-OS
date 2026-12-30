"""Answers from the regulations, with a made-up book of them."""

import uuid

import pytest

from app.schemas.auth import CurrentUser
from app.services import rule_facts
from app.services.rule_facts import _FILLER, _OWN, _TOPICS, Book, _kind_of, grade_for, points_of, scale_of

BOOK = [
    (
        6,
        "R.9.5 The maximum number of credits a student can register in a semester is limited to 26. R.10.1 He/she may "
        "drop courses within ten working days of the commencement of the semester, with the written approval of the "
        "Faculty Advisor. Withdrawal from one or more registered courses after the specified date, will entail an FA.",
    ),
    (
        7,
        "R.11.1 A student is expected to complete the B.Tech. programme in eight semesters. However, a student may "
        "complete the programme at a slow pace within twelve semesters. R.12.1 Students are required to maintain a "
        "minimum of 70% attendance in every subject.",
    ),
    (
        8,
        "Leave granted is not considered for exemption/condonation. Any student failing to secure this, will not be "
        "eligible to appear for the end-semester examination in that course. he/she will be awarded \u2018FA\u2019 grade, "
        "indicating, \u201cfailed due to insufficient attendance\u201d which will appear in the grade card. Students awarded "
        "\u2018FA\u2019 grade in a course, shall re-register for the course, when offered next.",
    ),
    (
        11,
        "Relative grading system is adopted to award the letter grade. The letter grades are awarded by the Class "
        "Committee. Letter Grade: O | Grade Points: 10 | Ratings: Outstanding Letter Grade: A+ | Grade Points: 9.5 | "
        "Ratings: Excellent Letter Grade: A | Grade Points: 9 | Ratings: Very Good Letter Grade: B+ | Grade Points: 8 "
        "| Ratings: Good Letter Grade: B | Grade Points: 7 | Ratings: Above Average Letter Grade: C | Grade Points: 6 "
        "| Ratings: Average Letter Grade: P | Grade Points: 5 | Ratings: Pass",
    ),
    (
        14,
        "Secured a pass grade \u201cP\u201d or better in the course. The request should be made within 9 days of publication of results",
    ),
    (
        15,
        "Letter Grade: F FA | Grade Points: 0 0 | Ratings: Fail Failed due to shortage of Attendance. The grade awarded "
        "to the student will be one grade higher.",
    ),
    (
        16,
        "Mark Range: Lower bound | Upper Bound Grade: O | Grade Points: 10 | Mark Range: 93 | 100 Grade: A+ | Grade "
        "Points: 9.5 | Mark Range: 85 | 92 Grade: A | Grade Points: 9 | Mark Range: 78 | 84 Grade: B+ | Grade Points: 8 "
        "| Mark Range: 71 | 77 Grade: B | Grade Points: 7 | Mark Range: 64 | 70 Grade: C | Grade Points: 6 | Mark Range: "
        "57 | 63 Grade: P | Grade Points: 5 | Mark Range: 50 | 56 Grade: F | Grade Points: 0 | Mark Range: 0 | 49",
    ),
    (
        24,
        "Candidates securing a CGPA of 9.00 and above \u2013 \u201cFIRST CLASS WITH DISTINCTION\u201c. Candidates securing a CGPA "
        "between 7.00 and 8.99 \u2013 \u201cFIRST CLASS\u201d",
    ),
]


def book() -> Book:
    return Book(None, "the regulations", BOOK)  # type: ignore[arg-type]


def answer(question: str) -> str:
    topic = next(write for pattern, write in _TOPICS if pattern.search(question))
    return "\n".join(topic(book(), question))


@pytest.mark.parametrize(
    ("question", "said"),
    [
        ("minimum attendance", "at least **70% attendance in every course**. [1]\nWith less you can't write"),
        ("is 65 percent attendance ok", "65% attendance is too little: every course needs at least **70%**. [1]"),
        ("is 81% attendance ok in sem 4", "81% attendance is enough"),
        ("medical leave attendance rules", "A leave that was granted doesn't lower this limit. [2]"),
        ("how many credits can i take", "at most **26 credits in a semester**. [1]"),
        ("can i drop a course", "within the first **ten working days of the semester**"),
        ("maximum duration of btech", "up to **twelve semesters**"),
        ("grade for 85 marks", "There 85 is an **A+**. [3] In a regular course it can be another grade."),
        ("grading system", "| A+ | 9.5 | Excellent |"),
        ("grading system", "| O | 10 | Outstanding |"),
        ("grading system", "| F | 0 | Fail |"),
        ("what is a+ grade", "**A+** gives 9.5 grade points: Excellent."),
        ("what is fa grade", "**FA** means that you failed a course because your attendance was below 70%. [1]"),
        ("68 marks in nptel which grade", "68 marks are a **B**. [1] You get one grade higher, so **B+**. [2]"),
        ("passing marks", "a **P** grade (5 points) or better. [1]"),
        ("revaluation rules", "**within 9 days** of the results"),
        ("is 9.1 cgpa first class", "A CGPA of 9.1 is enough for **first class with distinction**. [1]"),
        ("is 7.4 first class", "**Yes**, a CGPA of 7.4 is **first class**. [1]"),
        ("is 6.8 cgpa first class", "**No**, a CGPA of 6.8 is below first class, which starts at 7.00. [1]"),
        ("cgpa for first class", "**First class**: a CGPA between 7.00 and 8.99. [1]"),
    ],
)
def test_the_book_answers(question, said):
    assert said in answer(question)


def test_the_tables_of_the_book():
    assert [(grade, value) for grade, (value, _) in points_of(book()).items()] == [
        ("O", 10),
        ("A+", 9.5),
        ("A", 9),
        ("B+", 8),
        ("B", 7),
        ("C", 6),
        ("P", 5),
        ("F", 0),
    ]
    marks = {100: "O", 92.5: "O", 92.4: "A+", 84.6: "A+", 50: "P", 49.4: "F", 0: "F"}
    assert {one: grade_for(one, scale_of(book())) for one in marks} == marks


@pytest.mark.parametrize(
    "question", ["what is my attendance", "show my cgpa", "how much is my attendance", "my grades"]
)
def test_records_that_only_the_university_has(question):
    assert _OWN.search(question)


@pytest.mark.parametrize(
    "question", ["how is my cgpa calculated", "is my attendance of 80 enough", "if i fail my exam"]
)
def test_the_rule_about_an_own_record(question):
    assert not _OWN.search(question)


def test_every_source_holds_what_was_quoted():
    regulations = book()
    said = " ".join(rule_facts._attendance(regulations, "minimum attendance"))
    assert "**FA** grade" in said
    assert list(regulations.quoted) == [7, 8]
    assert "minimum of 70% attendance" in regulations.quoted[7][0]


def test_a_book_with_other_words_says_nothing():
    silent = Book(None, "another book", [(1, "Students attend all classes.")])  # type: ignore[arg-type]
    assert all(write(silent, "minimum attendance and grades") == [] for _, write in _TOPICS)


@pytest.mark.parametrize("question", ["attendance of sports day", "grade a hotel", "credits of dbms", "pass the ball"])
def test_other_words_are_left_to_others(question):
    assert not set(question.split()) <= _FILLER


@pytest.mark.parametrize(
    ("department", "batch", "text", "kind"),
    [
        ("CSE", 2025, "attendance", "computing"),
        ("ECE", 2024, "attendance", "engineering"),
        ("ECE", 2021, "attendance", "2019"),
        ("ECE", 2024, "attendance for 2020 batch", "2019"),
        ("CSE", 2025, "mtech attendance", "mtech"),
        ("MTECH-VLSI-DESIGN", 2025, "attendance", "mtech"),
        ("MSC-PHYSICS", 2025, "attendance", None),
    ],
)
def test_the_book_of_the_own_batch(department, batch, text, kind):
    user = CurrentUser(
        id=uuid.uuid4(),
        email="a@example.edu",
        full_name="A",
        role="student",
        department_code=department,
        regulation_year=None,
        batch_year=batch,
    )
    assert _kind_of(user, text) == kind
