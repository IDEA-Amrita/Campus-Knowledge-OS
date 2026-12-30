"""How single questions are read, without a database. All people and courses here are made up."""

import re
from datetime import datetime, time
from uuid import uuid4

import pytest

from app.models import ClassUpdate, Document, TimetableEntry
from app.schemas.chat import Lookup
from app.services import (
    advisor_service,
    class_service,
    course_names,
    course_reader,
    food_service,
    hours_service,
    people_service,
    place_service,
    room_service,
    teacher_service,
    timetable_service,
)
from app.services.course_names import Course
from app.services.teacher_service import Person, people_in
from app.services.timetable_service import INDIA, Week

MONDAY = datetime(2026, 12, 28, 9, 30, tzinfo=INDIA)


def lesson(weekday: int, start: str, end: str, title: str, section: str = "B", **more) -> TimetableEntry:
    return TimetableEntry(
        weekday=weekday, starts_at=time.fromisoformat(start), ends_at=time.fromisoformat(end), title=title,
        section=section, semester=4, department_code="CSE", is_lab=more.pop("is_lab", False), **more,
    )  # fmt: skip


@pytest.fixture
def teacher() -> Person:
    document = Document(id=uuid4(), title="CSE B", filename="b.pdf", metadata_json={"extraction": {}})
    held = [
        lesson(1, "09:00", "10:00", "Rocket Science", room="A1"),
        lesson(1, "11:00", "12:00", "Moon Studies", room="A2"),
        lesson(3, "09:00", "11:00", "Rocket Lab", is_lab=True),
    ]
    name, words, initials = people_in("Dr. Q. Zebra")[0]
    return Person(name, words, initials, [(item, document, False) for item in held])


def test_the_next_class_of_a_teacher(teacher):
    now = teacher_service._next(teacher, MONDAY).direct
    assert "has a class now: **Rocket Science** for CSE B (semester 4) [1], 09:00 to 10:00, A1" in now
    assert "The next class is today: **Moon Studies**" in now
    later = teacher_service._next(teacher, MONDAY.replace(hour=13)).direct
    assert "The next class of **Dr. Q. Zebra** is on Wednesday: **Rocket Lab**" in later


def test_the_classes_of_a_teacher_are_counted(teacher):
    week = teacher_service._hours(teacher, Lookup(tool="timetable"), "how many classes in a week").direct
    assert "has **3 classes** in a week, 1 of them a lab:" in week
    monday = Lookup(tool="timetable", weekdays=["monday"])
    assert "has **2 classes** on Monday:" in teacher_service._hours(teacher, monday, "how many classes").direct


@pytest.mark.parametrize(
    ("message", "own"),
    [
        ("what classes do i teach today", True),
        ("when is my next class", True),
        ("am i free on friday slot 4", True),
        ("my timetable", True),
        ("my class advisors", False),
        ("is there class tomorrow", False),
        ("how many classes do i have in a week", True),
        ("do i need a hall ticket", False),
        ("application form for transcripts of my class", False),
    ],
)
def test_the_own_hours_of_a_teacher(message, own):
    assert teacher_service.asks_own_hours(message) == own


def test_advisors_who_share_a_surname():
    rows = [{"name": "Dr. Q Zebra", "email": "q"}, {"name": "Ms. R Zebra", "email": "r"}]
    assert advisor_service._row_of("Ms. R. Zebra", rows)["email"] == "r"
    assert advisor_service._row_of("Dr. Q. Zebra", rows)["email"] == "q"
    assert advisor_service._row_of("Dr. S. Lion", rows) is None


def test_the_class_after_the_next_one():
    week = Week("BTech", "CSE", "B", 4, Document(id=uuid4(), title="T", filename="t.pdf", metadata_json={}))
    week.classes = [lesson(1, "10:00", "11:00", "Rocket Science"), lesson(1, "11:00", "12:00", "Moon Studies")]
    said = timetable_service._at_the_moment(week, "what is my class after the next class", MONDAY).direct
    assert "next class is today: **Rocket Science**" in said and "The class after it: **Moon Studies**" in said
    assert "Moon Studies" not in timetable_service._at_the_moment(week, "next class", MONDAY).direct


def updates() -> list[ClassUpdate]:
    return [
        ClassUpdate(course_name="Optimization Techniques", course_code="23MAT206", kind="evaluation"),
        ClassUpdate(course_name="Operating Systems", course_code="23CSE214", kind="evaluation"),
    ]


@pytest.mark.parametrize(
    ("message", "course"),
    [
        ("when is maths test", "Optimization Techniques"),
        ("is optimization test over", "Optimization Techniques"),
        ("os quiz", "Operating Systems"),
        ("any test", None),
    ],
)
def test_the_course_of_a_posted_test(message, course):
    assert class_service._courses_named(message, updates()) == ({course} if course else set())


def course(name: str, code: str = "23CSE101", regulation: str = "2023", semester: int | None = 4) -> Course:
    return Course(code, name, semester, False, "CSE", regulation)


def test_numbers_of_course_names_in_either_writing():
    known = [
        course("Project - Phase \u2013 1", "19CSE495", "2019", 7),
        course("Project Phase-I", "23CSE399", "2023", 6),
        course("Project Phase II", "23CSE498", "2023", 7),
    ]
    found = course_names.find("project phase 1", known, lambda word: False)
    assert found.sure == 3 and {one.code for one in found.courses} == {"19CSE495", "23CSE399"}
    assert [one.code for one in course_names.meant(found.courses, "2023", None)] == ["23CSE399"]
    assert course_names.find("project phase ii", known, lambda word: False).courses[0].code == "23CSE498"
    # At the start of a name it is a letter.
    assert course("I Learn Tamil").plain == "i learn tamil"


@pytest.mark.parametrize(
    ("message", "branch", "course"),
    [
        ("does mechanical have os", "mechanical", "os"),
        ("do civil students study operating systems", "civil", "operating systems"),
        ("is there os in mee", "mee", "os"),
        ("dbms in ece", "ece", "dbms"),
        ("is there a course called os in eee", "eee", "os"),
    ],
)
def test_whether_a_branch_has_a_course(message, branch, course):
    found = next(match for pattern in course_reader._HAS_IT if (match := pattern.match(message)))
    assert (found["branch"], found["course"]) == (branch, course)


def test_no_programme_is_called_ai_and_ml():
    for text in ("btech ai and ml sem 3 courses", "aiml branch subjects", "ai & ml department"):
        assert course_reader._AI_AND_ML.search(text) and course_reader._DEGREE_CUE.search(text)
    assert not course_reader._DEGREE_CUE.search("minor in ai and ml")


@pytest.mark.parametrize(
    ("message", "asks"),
    [
        ("when is placement season", True),
        ("which companies come for placement", True),
        ("when does placement season start and who do i contact", True),
        ("placement officer", False),
        ("when does the placement test of the language course start", False),
    ],
)
def test_the_season_of_the_placements(message, asks):
    known = hours_service._FILLER | hours_service._SMALL_WORDS | hours_service._WITH_PLACEMENTS
    read_so = hours_service._PLACED.search(message) and not set(re.findall(r"[a-z]+", message)) - known
    assert bool(read_so) == asks


@pytest.mark.parametrize("message", ["hod timings", "office hours of hod", "when can i meet the hod"])
def test_when_somebody_can_be_met(message):
    assert people_service._VISITS.search(message)


def test_a_park_is_no_parking_area():
    park = place_service.asked_about("is there a park near campus")
    assert park and "Children's park" in (park.direct or "")
    parking = place_service.asked_about("where can i park my bike")
    assert parking and "parking" in (parking.direct or "").lower()


@pytest.mark.parametrize(
    ("title", "code", "official", "shown"),
    [
        ("21ABC213", "21ABC213", "Rocket Science", "Rocket Science"),
        ("21ABC213 (II Sem M.Tech ABC)", "21ABC213", "Rocket Science", "Rocket Science (II Sem M.Tech ABC)"),
        ("Roket Science \u2013 Discussion Hour", "21ABC213", "Rocket Science", "Rocket Science \u2013 Discussion Hour"),
        ("Moon and Stars", "21ABC214", "Moon & Stars", "Moon & Stars"),
        ("Moon Practice \u2013 A (Lab)", "21ABC215", "Moon Practice - A", "Moon Practice - A (Lab)"),
        ("PE2:Rovers", None, None, "Rovers"),
        ("Values Programme II", "21ABC216", "Lessons of the Moon", "Values Programme II"),
        ("Mathematics I", "21ABC217", "Mathematics II", "Mathematics I"),
        ("Moon Law", "21ABC218", "MOON LAW AND ORDER", "Moon Law and Order"),
    ],
)
def test_the_name_of_a_class(title, code, official, shown):
    assert timetable_service.shown(title, code, official) == shown


@pytest.mark.parametrize(
    ("message", "free"),
    [("room free now in ab3", True), ("any room is free", True), ("which rooms are free", True), ("room mates", False)],
)
def test_free_rooms_in_any_order(message, free):
    assert bool(room_service._ANY.search(message)) == free


def test_which_day_a_dish_comes():
    for message in ("is there egg any day", "which day is egg there", "what day do we get dosa"):
        assert food_service._ON_WHICH_DAY.search(message)
    assert not food_service._ON_WHICH_DAY.search("when dinner")
