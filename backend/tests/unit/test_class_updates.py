from datetime import date, time

import pytest

from app.services.class_service import (
    _ASKS,
    _NOT_MINE,
    _PLAN,
    _WHEN,
    _date_in,
    _time_in,
    _window,
    batch_in,
)
from app.services.study_service import spread

TODAY = date(2026, 12, 26)  # A Saturday.


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("jan 7th cseb lab eval 2", date(2027, 1, 7)),
        ("quiz on 7/1", date(2027, 1, 7)),
        ("quiz on 07-01-2027", date(2027, 1, 7)),
        ("viva tomorrow", date(2026, 12, 27)),
        ("test this monday", date(2026, 12, 28)),
        ("test on friday", date(2027, 1, 1)),
        ("lab eval 2 daa", None),
        ("quiz on 31/2", None),
    ],
)
def test_the_date_of_a_line(text, day):
    assert _date_in(text, TODAY) == day


@pytest.mark.parametrize(
    ("text", "at"),
    [("at 2pm", time(14)), ("10:30 am", time(10, 30)), ("2:15", time(14, 15)), ("eval 2", None), ("12 pm", time(12))],
)
def test_the_time_of_a_line(text, at):
    assert _time_in(text) == at


@pytest.mark.parametrize(("semester", "batch"), [(4, 2025), (6, 2024), (2, 2026), (8, 2023)])
def test_the_batch_of_a_semester(semester, batch):
    assert batch_in(semester, TODAY) == batch


@pytest.mark.parametrize(
    "text",
    [
        "which all evaluation will be there this week",
        "any quiz tomorrow",
        "when is the daa lab eval",
        "my assignments due",
    ],
)
def test_questions_about_class_updates(text):
    assert _ASKS.search(text) and _WHEN.search(text) and not _NOT_MINE.search(text)


@pytest.mark.parametrize(
    "text",
    ["what is the evaluation pattern of daa", "how is the lab evaluation done", "evaluation scheme for this course"],
)
def test_questions_about_grading_are_not(text):
    assert _NOT_MINE.search(text)


def test_plan_words():
    assert (
        _PLAN.search("make a study plan")
        and _PLAN.search("plan my week")
        and not _PLAN.search("floor plan of the library")
    )


def test_weeks():
    assert _window("this week", TODAY)[:2] == (TODAY, date(2027, 1, 3))  # On a weekend, the coming one.
    assert _window("this week", date(2026, 12, 29))[:2] == (date(2026, 12, 29), date(2027, 1, 3))
    assert _window("next week", TODAY)[:2] == (date(2026, 12, 28), date(2027, 1, 3))


def test_a_plan_keeps_the_order_and_a_day_to_revise():
    plan = spread([(date(2026, 12, 30), ["a", "b"], "revise"), (date(2026, 12, 29), ["c"], "revise")], TODAY)
    assert [day.day for day, _ in plan.items()] == [26, 27, 28, 29]
    done = [part for parts in plan.values() for part in parts]
    assert done.index((0, "a")) < done.index((0, "b")) < done.index((0, "revise"))
    assert plan[date(2026, 12, 29)] == [(0, "revise")] and (1, "revise") in plan[date(2026, 12, 28)]
    assert max(len(parts) for parts in plan.values()) <= 2


@pytest.mark.parametrize("due", [TODAY, date(2026, 12, 27)])
def test_a_plan_with_no_time_left(due):
    assert spread([(due, ["a", "b", "c"], "revise")], TODAY) == {TODAY: [(0, "a"), (0, "b"), (0, "c"), (0, "revise")]}
