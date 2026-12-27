"""Sentences as students write them: who gets to read them, and what is never made of them."""

from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.ai.grounded_generator import check
from app.ai.llm import compact_schema
from app.schemas.chat import Lookup, Plan
from app.services import quick_plan
from app.services.pyq_service import _says, sharpen
from app.services.search_service import Evidence
from app.services.study_service import Part, Task, names_in_papers, reports, understand


@pytest.mark.parametrize(
    "message",
    [
        "teach me normalization using pyqs",
        "explain k map simplification using previous year questions",
        "teach me sql joins from the pyq",
        "unit wise pyqs for dbms",
        "most repeated pyqs in dbms",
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
