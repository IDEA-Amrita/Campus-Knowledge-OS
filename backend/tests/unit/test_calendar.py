from datetime import date

import pytest

from app.processing.campus.calendar import describe_calendar, read_calendar
from app.services.calendar_service import Calendar, _asks_what_follows, contradicted, day_named, with_weekday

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


@pytest.mark.parametrize(
    ("message", "asks"),
    [
        ("jan 7 2027 which day's timetable", True),
        ("jan 9 which timetable do we follow", True),
        ("what day order is it on 9 jan 2027", True),
        ("is there class on jan 7 2027", True),
        ("which day's timetable is followed tomorrow", True),
        ("which day's timetable for cse b on jan 9", False),
        ("cse b timetable on jan 9", False),
        ("what day is the dbms quiz", False),
        ("which days are holidays", False),
    ],
)
def test_what_a_date_follows(message, asks):
    assert _asks_what_follows(message) == asks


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
