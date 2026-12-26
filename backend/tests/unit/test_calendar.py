from datetime import date

import pytest

from app.processing.campus.calendar import describe_calendar, read_calendar
from app.services.calendar_service import day_named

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
    assert first == "" and "Friday 25 December 2026: Holiday - Christmas" in second and "18 December" not in second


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
