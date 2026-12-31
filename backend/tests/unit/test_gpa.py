"""The averages, and how grades in a sentence are read. All courses here are made up."""

from decimal import Decimal

import pytest

from app.models import Document
from app.services import gpa_reader, gpa_service
from app.services.gpa_service import Row, Semester

POINTS = {"O": 10, "A+": 9.5, "A": 9, "B+": 8, "B": 7, "C": 6, "P": 5, "F": 0}


def plan(number: int = 4, before: int | None = 64, whole: int | None = 162) -> Semester:
    rows = [
        Row("21ABC201", "Rocket Science", Decimal(4), 5, "21ABC201"),
        Row("21ABC202", "Moon Studies", Decimal(3), 5, "21ABC202"),
        Row("slot-0", "Free Elective I", Decimal(2), 5),
        Row("21LIV390", "Live-in-Labs I", Decimal(3), 5, "21LIV390", optional=True),
    ]
    earlier, degree = (None if one is None else Decimal(one) for one in (before, whole))
    return Semester("ABC", "B.Tech ABC", "2021", number, Document(), rows, [], earlier, degree, [1, 4])


def test_the_average_of_a_semester():
    grades = {"21ABC201": "A", "21ABC202": "B+", "slot-0": "O"}
    result = gpa_service.calculate(plan(), POINTS, grades, Decimal("7.8"))
    # (4x9 + 3x8 + 2x10) / 9 = 80 / 9, and (7.8x64 + 80) / 73.
    assert (result.semester.value, result.overall.value) == (Decimal("8.89"), Decimal("7.93"))
    assert result.missing == []  # The optional course is not missed.
    assert gpa_service.steps(plan(), result, Decimal("7.8"), Decimal(64)) == [
        "SGPA = (4\u00d79 + 3\u00d78 + 2\u00d710) \u00f7 9 = 80 \u00f7 9 = 8.89",
        "CGPA = (7.8\u00d764 + 80) \u00f7 (64 + 9) = 579.2 \u00f7 73 = 7.93",
    ]


def test_a_failed_course_counts_and_an_optional_one_can():
    failed = gpa_service.calculate(plan(), POINTS, {"21ABC201": "F", "21ABC202": "A"})
    assert failed.semester.value == Decimal("3.86")  # 27 / 7
    assert [row.name for row in failed.missing] == ["Free Elective I"]
    taken = gpa_service.calculate(plan(), POINTS, {"21LIV390": "O", "21ABC202": "A"})
    assert taken.semester.value == Decimal("9.50")


def test_the_first_semester_has_nothing_before_it():
    result = gpa_service.calculate(plan(1, 0), POINTS, {"21ABC201": "A"}, wanted=Decimal(9))
    assert result.overall.value == result.semester.value == Decimal("9.00")
    assert result.target.needed == Decimal("9.00")


@pytest.mark.parametrize(
    ("so_far", "wanted", "needed", "grade"),
    [("7.8", "8", "9.43", "A+"), ("7.8", "7.5", "5.37", "C"), ("9.5", "8", "0", "P"), ("6", "9", "30.34", None)],
)
def test_what_a_wanted_average_takes(so_far, wanted, needed, grade):
    target = gpa_service.calculate(plan(), POINTS, {}, Decimal(so_far), wanted=Decimal(wanted)).target
    assert (target.needed, target.grade) == (Decimal(needed), grade)
    if target.needed <= 10:
        # With the average that is named, the wanted one is reached.
        assert gpa_service.rounded((Decimal(so_far) * 64 + target.needed * 9) / 73) >= Decimal(wanted)


def test_without_the_credits_before_it_there_is_no_new_average():
    result = gpa_service.calculate(plan(before=None), POINTS, {"21ABC201": "A"}, Decimal(8), wanted=Decimal(9))
    assert result.semester and result.overall is None and result.target is None
    known = gpa_service.calculate(plan(before=None), POINTS, {"21ABC201": "A"}, Decimal(8), Decimal(40))
    assert known.overall.value == Decimal("8.09")  # (320 + 36) / 44


@pytest.mark.parametrize(
    ("message", "pairs"),
    [
        ("os A, daa B+, coa 88", [("os", "a"), ("daa", "b+"), ("coa", "88")]),
        ("my grades os a daa b plus coa a+", [("os", "a"), ("daa", "b+"), ("coa", "a+")]),
        ("i got o in os and b in daa", [("os", "o"), ("daa", "b")]),
        ("88 in os 92 in machine learning", [("os", "88"), ("machine learning", "92")]),
        ("os: A+ - coa: B", [("os", "a+"), ("coa", "b")]),
        ("what if os is 91.5", [("os", "91.5")]),
    ],
)
def test_grades_beside_their_courses(message, pairs):
    found, left = gpa_reader._pairs(gpa_reader._tidy(message))
    assert (found, left) == (pairs, [])


@pytest.mark.parametrize(
    ("message", "grade"),
    [
        ("a in all subjects", "a"),
        ("if i get b+ in every course", "b+"),
        ("all a+", "a+"),
        ("straight o's", "o"),
        ("the rest is a", "a"),
        ("a in os", None),
    ],
)
def test_one_grade_for_all(message, grade):
    found = gpa_reader._ALL.search(gpa_reader._tidy(message))
    assert (next(one for one in found.groups() if one) if found else None) == grade


@pytest.mark.parametrize(
    ("message", "before", "so_far", "target", "this_time"),
    [
        ("what sgpa do i need to get 8.5 cgpa, my cgpa is 8.1", {}, "8.1", "8.5", None),
        ("my cgpa is 7.8 what should i score to reach 8", {}, "7.8", "8", None),
        ("i have 8.1 cgpa and expect 9 sgpa this sem", {}, "8.1", None, "9"),
        ("what will be my cgpa if i have 8 now", {}, "8", None, None),
        ("and for 8", {"tool": "gpa"}, None, "8", None),
        ("8.1", {"tool": "gpa"}, "8.1", None, None),
    ],
)
def test_the_averages_in_a_message(message, before, so_far, target, this_time):
    asked = gpa_reader._Asked()
    gpa_reader._averages(asked, gpa_reader._tidy(message), before)
    wanted = tuple(None if one is None else Decimal(one) for one in (so_far, target, this_time))
    assert (asked.so_far, asked.target, asked.this_time) == wanted


@pytest.mark.parametrize("message", ["8.2 cgpa in percentage", "is 7.4 first class", "minimum cgpa for a minor"])
def test_rules_are_left_to_the_regulations(message):
    assert gpa_reader._RULES.search(message)
