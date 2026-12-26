"""Study plans: topics in the syllabus, what a student says they finished, and the days that are left."""

from datetime import date
from uuid import uuid4

import pytest

from app.services.class_service import _PLAN, _PROGRESS, _STUDY_DAY, _named_by_a_word
from app.services.search_service import Evidence
from app.services.study_service import (
    Part,
    Task,
    Unit,
    narrowed,
    parts_from,
    place,
    printed_topics,
    reports,
    topics_of,
    understand,
    whole,
)

TODAY = date(2026, 12, 28)
SOURCE = Evidence(uuid4(), "Curriculum", 1, "Unit", "text", None)
UNITS = [
    Unit(1, printed_topics("Logic gates - Boolean algebra - Karnaugh map - Tabular\nmethod for minimization."), SOURCE),
    Unit(
        2,
        printed_topics(
            "Combinational circuits: Fast adders - Multiplexers - Decoders. Dynamic Programming: Introduction, "
            "0-1 Knapsack problem, Longest Common Subsequence. Relations: 1NF, 2NF, 3NF, BCNF."
        ),
        SOURCE,
    ),
    Unit(3, printed_topics("D flip-\nflops - Asynchronous Counters, Synchronous Counters - Backtracking"), SOURCE),
]


def test_the_printed_topics_of_a_unit():
    assert UNITS[0].printed[2:] == [(None, "Karnaugh map"), (None, "Tabular method for minimization")]
    assert ("Dynamic Programming", "0-1 Knapsack problem") in UNITS[1].printed
    assert UNITS[2].printed[0] == (None, "D flip-flops")


@pytest.mark.parametrize(
    ("topic", "unit", "covers"),
    [
        ("k-map", 1, ["Karnaugh map"]),
        ("mux", 2, ["Multiplexers"]),
        ("dp", 2, ["0-1 Knapsack problem", "Longest Common Subsequence"]),
        ("normalization", 2, ["1NF", "2NF", "3NF", "BCNF"]),
        ("counters", 3, ["Asynchronous Counters", "Synchronous Counters"]),
        ("backtrackin", 3, ["Backtracking"]),
        ("multiplexers", 2, []),
        ("quantum physics", None, []),
    ],
)
def test_a_posted_topic_is_found_in_the_syllabus(topic, unit, covers):
    part = place(topic, UNITS)
    assert (part.name, part.unit, part.covers) == (topic, unit, covers)


def test_units_and_missing_topics():
    assert topics_of("unit 1 and 2, joins + views") == ["unit 1", "unit 2", "joins", "views"]
    assert topics_of("Units 1 to 3") == ["unit 1", "unit 2", "unit 3"]
    assert [part.name for part in parts_from(["unit 1", "dp"], UNITS)] == ["Unit 1", "dp"]
    parts = whole(UNITS[1])
    assert [part.name for part in parts] == ["Unit 2, part 1", "Unit 2, part 2"]
    assert {part.unit for part in parts_from([], UNITS)} == {1, 2, 3}  # No topics: the whole syllabus.
    assert parts_from([], []) == []


def tasks() -> list[Task]:
    def task(course: str, *names: str) -> Task:
        parts = [Part(name, planned_for=TODAY) for name in names]
        return Task(course, date(2027, 1, 2), course, "Quiz", "evaluation", parts, SOURCE, course)

    return [
        task("Digital Electronics", "k-map", "multiplexers", "counters"),
        task("Database Management Systems", "sql joins", "normalization", "Unit 2, part 1", "Unit 2, part 2"),
    ]


@pytest.mark.parametrize(
    ("said", "done", "left"),
    [
        ("i finished k-map", {"k-map"}, set()),
        ("i have finished kmap and multiplexers but not counters", {"k-map", "multiplexers"}, {"counters"}),
        ("done with joins", {"sql joins"}, set()),
        ("i didn't finish normalization and joins", set(), {"normalization", "sql joins"}),
        ("covered unit 2 part 1", {"Unit 2, part 1"}, set()),
        ("finished unit 2 of dbms", {"Unit 2, part 1", "Unit 2, part 2"}, set()),
        ("finished everything in digital electronics except counters", {"k-map", "multiplexers"}, {"counters"}),
        ("i finished everything for today except normalization", None, {"normalization"}),
        ("i studied nothing yesterday", set(), set()),
        ("i didn't study anything", set(), set()),
    ],
)
def test_what_a_student_finished(said, done, left):
    assert reports(said)
    found = understand(said, tasks(), TODAY)
    assert found is not None
    if done is None:
        assert len(found[0]) == 6
    else:
        assert {part.name for part in found[0]} == done
    assert {part.name for part in found[1]} == left


@pytest.mark.parametrize("said", ["i have completed three years of my degree", "i finished my hostel form"])
def test_other_things_that_were_finished(said):
    assert understand(said, tasks(), TODAY) is None


@pytest.mark.parametrize(
    "text",
    ["how many credits are completed in sem 3", "what is covered in unit 2", "is the course done in sem 4", "hello"],
)
def test_questions_are_no_reports(text):
    assert not reports(text)


def test_the_words_for_plans_and_progress():
    for text in ("what should i study today", "make my plan again", "replan", "plan my week"):
        assert _PLAN.search(text), text
    assert _STUDY_DAY.search("what should i study tomorrow") and not _STUDY_DAY.search("plan for the quiz on friday")
    for text in ("what is left", "show my progress", "how much have i covered"):
        assert _PROGRESS.search(text), text
    assert not _PROGRESS.search("what is pending in the fee office")


@pytest.mark.parametrize(
    ("asked", "topics"),
    [
        ("show past questions on these topics", 7),
        ("give me pyqs for normalization", ["normalization"]),
        ("pyqs of kmap and joins", ["k-map", "sql joins"]),
        ("past questions on unit 2 part 1", ["Unit 2, part 1"]),
        ("previous year questions for digital electronics", 7),  # The list was already cut to the course.
        ("pyqs on flip flops", None),
    ],
)
def test_past_questions_of_one_topic(asked, topics):
    found = narrowed(asked, tasks())
    if topics is None:
        assert found is None
        return
    names = [part.name for task in found for part in task.parts]
    assert names == topics if isinstance(topics, list) else len(names) == topics


def test_past_questions_of_the_only_course():
    assert narrowed("previous year questions for digital", tasks()[:1]) == tasks()[:1]


def test_a_course_named_by_one_word():
    names = {"Digital Electronics", "Design and Analysis of Algorithms", "Modern Physics"}
    assert _named_by_a_word("what topics for the digital quiz", names) == {"Digital Electronics"}
    assert _named_by_a_word("design a study plan for this week", names) == set()
