from datetime import date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.processing.campus.calendar import OTHER_FIRST_YEARS, describe_calendar, read_calendar
from app.services.calendar_days import Calendar, group_of
from app.services.calendar_reader import answer
from app.services.calendar_service import contradicted, day_named, with_weekday

HEAD = ["Date", "Day", "Status", "IV yr", "Particulars"]
MONTH = [
    HEAD,
    ["Dec-26", None, None, None, None],
    ["18", "Fri", "W", "CD 9", ""],
    ["19", "Sat", "W", "CD 10", "Wednesday's Timetable"],
    ["20", "Sun", "Holiday", None, None],
    ["21", "Tue", "W", "", "Printed with the wrong weekday"],
    ["25", "Fri", "Holiday - Christmas", None, None],
    ["28", "Mon", "W", "Winter Break", None],
    ["31", "Thu", "W", "", "Last Instruction Day -\nI Yr"],
]


def test_the_calendar_table_becomes_days():
    days = {day["date"]: day for day in read_calendar([[["a", "b", "c"]], MONTH], [1, 2])}
    assert "2026-12-21" not in days and len(days) == 6 and days["2026-12-28"]["notes"] == "Winter Break"
    assert days["2026-12-19"]["follows"] == "Wednesday" and not days["2026-12-19"]["holiday"]
    assert days["2026-12-25"]["holiday"] and days["2026-12-31"]["notes"] == "Last Instruction Day - I Yr"
    first, second = describe_calendar(list(days.values()), 2)
    assert (
        first == ""
        and "Friday 25 December 2026: Holiday - Christmas" in second
        and "18 December 2026: working day" in second
    )


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("is tomorrow a holiday", date(2026, 12, 26)),
        ("day after tomorrow leave?", date(2026, 12, 27)),
        ("is 26th jan a holiday", date(2027, 1, 26)),
        ("is december 31 working day", date(2026, 12, 31)),
        ("cse a classes on 15 of march", date(2027, 3, 15)),
        ("may i know the holidays", None),
        ("sem 4 cse b monday", None),
    ],
)
def test_the_date_a_message_names(message, expected):
    assert day_named(message, date(2026, 12, 25)) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("jan 7 2027 which day's timetable", date(2027, 1, 7)),
        ("is 7th january, 2026 a holiday", date(2026, 1, 7)),
        ("which day order on 09/01/2027", date(2027, 1, 9)),
    ],
)
def test_a_typed_year_counts(message, expected):
    assert day_named(message, date(2026, 12, 29)) == expected


def test_a_date_with_its_year_becomes_a_weekday():
    assert with_weekday("cse b classes on jan 7 2027", date(2026, 12, 29)) == "cse b classes on thursday"


HOLIDAYS = {
    date(2027, 1, 1): "Holiday - New year",
    date(2027, 1, 15): "Holiday - Pongal",
    date(2027, 1, 26): "Holiday - Republic Day",
}
NOTES = {
    date(2027, 1, 9): "Thursday's Timetable",
    date(2027, 1, 30): "Friday's Timetable",
    date(2027, 2, 1): "Mid Term Examinations for higher semesters",
    date(2027, 4, 3): "Last Instruction Day - II Yr",
    date(2027, 4, 5): "End Semester Exam commencement - II Yr",
    date(2027, 1, 18): "Winter Break",
    date(2027, 1, 19): "Winter Break",
}


def _year() -> Calendar:
    """Made-up days from 28 December to 30 April, printed the way the college prints them."""
    days, number, day = {}, 0, date(2026, 12, 28)
    while day <= date(2027, 4, 30):
        notes = NOTES.get(day, "")
        off = day in HOLIDAYS or day.weekday() == 6 or (day.weekday() == 5 and not notes)
        held = not off and "Break" not in notes and day <= date(2027, 4, 3)
        number += held
        days[day] = {
            "date": day.isoformat(),
            "holiday": off,
            "status": HOLIDAYS.get(day, "Holiday") if off else "",
            "notes": notes,
            "follows": notes.split("'")[0] if "Timetable" in notes else None,
            "classes": {"2": number} if held else {},
            "page": day.month,
        }
        day += timedelta(1)
    return Calendar(SimpleNamespace(id=uuid4(), title="Academic Calendar", filename="c.pdf", source_url=None), days)


CALENDAR = _year()


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "jan 7 2027 which day's timetable",
            "Thursday 7 January 2027 is a working day. It follows the regular Thursday",
        ),
        (
            "jan 9 which timetable do we follow",
            "Saturday 9 January 2027 is a working day. It follows Thursday's timetable",
        ),
        ("what day order is it on 9 jan 2027", "It follows Thursday's timetable"),
        ("is 1 jan a holiday", "Friday 1 January 2027 is a holiday (New year)"),
        ("is tomorrow a holiday", "Tomorrow, Thursday 31 December 2026, is a working day"),
        ("do we have college on new years eve", "Thursday 31 December 2026, is a working day"),
        ("when is pongal", "15 January 2027"),
        ("when does mid sem start", "1 February 2027"),
        ("when do end sem exams start", "5 April 2027"),
        ("what is the last working day", "3 April 2027"),
        ("is this saturday working", "The next working Saturday is 9 January. It follows Thursday's timetable"),
        ("is 31 june a holiday", "There is no 31 June"),
        ("next holiday", "1 January 2027"),
    ],
)
def test_the_calendar_answers_by_itself(message, expected):
    found = answer(CALENDAR, message, datetime(2026, 12, 30, 10, 0), "2")
    assert found is not None and expected.lower() in (found.direct or found.missing or found.ask).lower(), found
    # Every date that is said is in the lines of the source, or was worked out.
    assert found.missing or found.ask or found.evidence


@pytest.mark.parametrize(
    "message",
    [
        "which day's timetable for cse b on jan 9",
        "cse b timetable on jan 9",
        "what day is the dbms quiz",
        "when is the exam of dbms",
        "is there a hackathon on 9 jan",
        "holiday homework for maths",
    ],
)
def test_a_question_about_something_else_is_not_for_the_calendar(message):
    assert answer(CALENDAR, message, datetime(2026, 12, 30, 10, 0), "2") is None


def test_a_day_without_classes_for_one_year_of_study():
    said = CALENDAR.say(date(2027, 4, 7), True, "2")
    assert "second years have no classes then" in said and "3 April 2027" in said and "5 April 2027" in said
    assert group_of(2025, date(2026, 12, 30)) == "2" and group_of(None, date(2026, 12, 30)) is None


def test_the_columns_of_the_first_years_are_told_apart():
    head = ["Date", "Day", "Status", "IV Yr", "II yr", "I Yr (ASE, ASAI)", "I Yr Int. M.Sc", "Particulars"]
    row = ["18", "Fri", "W", "CD 9", "CD 7", "CD 2", "CD 5", ""]
    (day,) = read_calendar([[head, ["Dec-26", *[None] * 7], row]], [1])
    assert day["classes"] == {"4": 9, "2": 7, "1": 2, OTHER_FIRST_YEARS: 5}


def test_a_written_answer_cannot_contradict_the_calendar():
    def day(when, holiday=False, notes=""):
        return {"holiday": holiday, "status": "Holiday - Pongal" if holiday else "", "notes": notes, "follows": None}

    calendar = Calendar(None, {date(2027, 1, 7): day(7), date(2027, 1, 15): day(15, True)})
    for wrong in (
        "The academic calendar lists Sunday 7 January 2027 as a Holiday, but it does not specify the timetable.",
        "January 7 2027 is listed as a Holiday in the Academic Calendar 2026-2027 [1].",
        "**Thursday, 7 January 2027** is a holiday.",
        "Classes run on 7 January 2027 (Sunday).",
        "Friday 15 January 2027 is a regular working day.",
    ):
        assert contradicted(wrong, calendar), wrong
    for right in (
        "Thursday 7 January 2027 is a working day [1].",
        "7 January 2027 is not a holiday.",
        "Friday 15 January 2027 is a holiday (Pongal).",
        "The exam is on Monday 1 March 2027.",
    ):
        assert contradicted(right, calendar) is None, right
    assert contradicted("The exam is on Sunday 1 March 2027.", None)
