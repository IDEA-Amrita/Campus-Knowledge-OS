"""Sentences as students write them: who gets to read them, and what is never made of them."""

from datetime import date, datetime, time
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.ai.grounded_generator import check
from app.ai.llm import compact_schema
from app.models import Document, TimetableEntry
from app.schemas.chat import Lookup, Plan
from app.services import calendar_service, quick_plan, timetable_service
from app.services.pyq_service import _says, sharpen
from app.services.search_service import Evidence
from app.services.study_service import Part, Task, names_in_papers, reports, understand
from app.services.timetable_service import Week


@pytest.mark.parametrize(
    "message",
    [
        "teach me normalization using pyqs",
        "explain k map simplification using previous year questions",
        "teach me sql joins from the pyq",
        "unit wise pyqs for dbms",
        "help me with dbms pyqs",
    ],
)
def test_a_sentence_that_only_mentions_papers_is_read_by_a_model(message):
    assert quick_plan.read(message, None) is None


@pytest.mark.parametrize(
    "message", ["normalization pyqs", "dbms pyq 2015", "previous year questions on deadlocks in os"]
)
def test_a_plain_request_for_papers_needs_no_model(message):
    assert quick_plan.read(message, None).tool == "papers"


@pytest.mark.parametrize(
    ("message", "general"),
    [
        ("how to become a data scientist", True),
        ("how does dijkstra work", True),
        ("how to apply for scholarship", False),
        ("how is cgpa calculated", False),
        ("who is the hod of cse", False),
    ],
)
def test_general_questions_are_told_from_those_about_the_campus(message, general):
    assert quick_plan.is_general(message) is general
    assert not (general and quick_plan.is_plain_search(message))


def test_a_plan_survives_one_wrong_field_but_not_being_empty():
    lookup = Lookup.model_validate(
        {"tool": "tutor", "about": "normalization", "unit": "unit 2", "weekdays": ["Someday"]}
    )
    assert (lookup.about, lookup.unit, lookup.weekdays) == (None, 2, [])
    assert Lookup(tool="courses", about="important_topics").tool == "papers"
    with pytest.raises(ValidationError):
        Plan(question="sughalle?")


def test_the_schema_sent_to_the_models_is_short_and_keeps_every_field():
    schema = compact_schema(Plan)
    assert set(schema["$defs"]["Lookup"]["properties"]) == set(Lookup.model_fields)
    assert len(str(schema)) < len(str(Plan.model_json_schema())) / 2


@pytest.mark.parametrize(
    ("message", "before", "after"),
    [
        ("10 mark questions from unit 2", {"tool": "papers"}, {"tool": "papers", "marks": 10}),
        ("unit wise pyqs for dbms", {"tool": "tutor", "course": "DBMS"}, {"tool": "papers", "about": "by_unit"}),
        ("most repeated questions in os", {"tool": "papers", "course": "OS"}, {"about": "important_topics"}),
        ("exam tomorrow, i know nothing", {"tool": "papers", "course": "OS"}, {"tool": "tutor", "about": None}),
        ("teach me joins", {"tool": "tutor", "topic": "joins"}, {"tool": "tutor", "about": None}),
    ],
)
def test_what_a_model_leaves_out_is_added_from_the_words(message, before, after):
    found = sharpen(Lookup(**before), message)
    assert {name: getattr(found, name) for name in after} == after


def test_asking_for_help_marks_nothing_as_finished():
    task = Task("1", date(2026, 12, 31), "DBMS", "Lab evaluation", "evaluation", [Part("joins")], None, "DBMS")
    for text in ("i have dbms exam tomorrow and i know nothing help", "i missed todays class what was taught"):
        assert not reports(text)
    assert understand("i have dbms exam tomorrow and studied nothing", [task], date(2026, 12, 27))[0] == []


def test_marks_are_no_date():
    source = Evidence(uuid4(), "Paper", 1, None, "SQL (15 marks) 2015", None)
    assert check("SQL has 39 marks in all [1]", "SQL has 39 marks", [source]).problem is None


def test_a_topic_is_looked_for_under_the_names_papers_use():
    for typed in ("Karnaugh map simplification", "k map simplification"):
        names = names_in_papers(typed)
        assert "k map" in names and "karnaugh map" in names
        assert any(_says("Design the minimal POS expression using K-Map.", name) for name in names)
    assert not _says("Convert the known mapping of a flip-flop", "k map")


@pytest.mark.parametrize(
    ("message", "lookup"),
    [
        ("what is my next class", {"tool": "timetable"}),
        ("do i have lab on wednesday", {"tool": "timetable", "labs_only": True}),
        ("am i free tomorrow afternoon", {"tool": "timetable", "after": "13:00"}),
        ("who teaches daa for us", {"tool": "timetable", "course": "daa", "about": "faculty"}),
        ("who teaches daa to cse b", {"programme": "CSE", "section": "B", "course": "daa", "about": "faculty"}),
        ("cse b timetable", {"tool": "timetable", "programme": "CSE", "section": "B"}),
        ("das a sem 2 friday timetable", {"programme": "DAS", "section": "A", "semester": 2}),
        ("is dbms theory or lab", {"tool": "courses", "course": "dbms"}),
        ("how many labs in sem 4", {"tool": "courses", "semester": 4, "labs_only": True}),
        ("does cse have chemistry", {"tool": "courses", "topic": "chemistry", "programme": "CSE"}),
        ("do we have any subject on blockchain", {"tool": "courses", "topic": "blockchain"}),
        ("how many credits do i need to pass out", {"tool": "courses", "about": "total_credits"}),
        ("hindi i credits cse 2023", {"course": "hindi i", "programme": "CSE", "regulation_year": 2023}),
        ("when is daa end sem", {"tool": "exams", "course": "daa", "exam_type": "end_semester"}),
        (
            "digital electronics mid sem paper",
            {"tool": "papers", "exam_type": "midterm", "query": "digital electronics"},
        ),
    ],
)
def test_everyday_questions_need_no_model(message, lookup):
    read = quick_plan.read(message, None)
    assert read is not None
    assert lookup.items() <= read.model_dump(exclude_defaults=True).items()


@pytest.mark.parametrize(
    "message",
    ["who teaches it", "is there class on 2nd saturday", "when does college start",
     "can i change my room", "how to improve cgpa"],
)  # fmt: skip
def test_what_the_rules_do_not_understand_is_left_alone(message):
    assert quick_plan.read(message, None) is None


@pytest.mark.parametrize(
    ("message", "asked", "tool", "about"),
    [
        ("how much weightage for internals in daa", {"tool": "tutor", "course": "DAA"}, "courses", "evaluation"),
        ("what is the attendance rule", {"tool": "tutor", "topic": "attendance"}, "search", None),
        ("honours degree credits", {"tool": "courses", "about": "total_credits"}, "search", None),
        ("explain regulations of voltage", {"tool": "tutor", "topic": "voltage regulation"}, "tutor", None),
    ],
)
def test_a_lesson_never_states_facts_of_the_campus(message, asked, tool, about):
    found = sharpen(Lookup.model_validate(asked), message)
    assert (found.tool, found.about) == (tool, about)


@pytest.mark.parametrize(
    ("message", "expected"),
    [("is there class on 2nd saturday", date(2027, 1, 9)), ("is 4th saturday working", date(2027, 1, 23))],
)
def test_the_second_saturday_is_a_date(message, expected):
    assert calendar_service.day_named(message, date(2026, 12, 27)) == expected


def test_what_is_running_now_and_next():
    def at(weekday, start, end, title):
        return TimetableEntry(weekday=weekday, starts_at=start, ends_at=end, title=title, is_lab=False)

    classes = [at(1, time(9), time(10), "Algorithms"), at(1, time(11), time(12), "Networks")]
    week = Week("BTech", "CSE", "B", 4, Document(id=uuid4(), title="Timetable", filename="t.pdf", metadata_json={}))
    week.classes = classes
    monday = datetime(2026, 12, 28, 9, 30)
    now = timetable_service._at_the_moment(week, "what class now", monday).direct
    assert "has this class now: **Algorithms**" in now and "next class is today: **Networks**" in now
    late = timetable_service._at_the_moment(week, "next class", monday.replace(hour=13)).direct
    assert "on Monday: **Algorithms**" in late  # A week later.


def test_the_semester_of_the_reader_is_filled_in():
    assert quick_plan.with_semester("what subjects do we have next sem", 4) == "what subjects do we have sem 5"
    assert quick_plan.with_semester("ece subjects next sem", 4) == "ece subjects next sem"
    assert quick_plan.with_semester("electives next sem", 4) == "electives in sem 5"
    assert quick_plan.with_semester("electives this sem", 4) == "electives in sem 4"
    assert quick_plan.with_semester("my elective this sem", 4) == "my elective"  # That one is in the timetable.
    assert quick_plan.with_semester("which electives can i take this sem", 4) == "which electives can i take in sem 4"


def test_explain_using_past_questions_asks_for_a_lesson():
    planned = Lookup(tool="papers", course="Digital Logic Design", topic="K-map", about="important_topics")
    taught = sharpen(planned, "explain k map simplification using previous year questions")
    assert (taught.tool, taught.topic, taught.about) == ("tutor", "K-map", None)
    assert sharpen(planned, "which topics are asked most in digital").tool == "papers"


@pytest.mark.parametrize(
    ("topic", "message", "about"),
    [
        ("SQL vs NoSQL", "previous year questions on sql vs nosql in dbms", None),
        ("SQL", "most asked questions on sql in dbms", "important_topics"),
        ("Database Management Systems", "what should i focus on from database management systems", "important_topics"),
        ("exam focus", "what should i focus on in dbms pyqs", "important_topics"),
    ],
)
def test_a_named_topic_is_not_answered_with_what_is_asked_most(topic, message, about):
    planned = Lookup(tool="papers", course="Database Management Systems", topic=topic, about="important_topics")
    assert sharpen(planned, message).about == about
