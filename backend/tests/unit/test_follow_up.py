"""Short messages that only make sense after the one before."""

import pytest

from app.ai.grounded_generator import _garbled
from app.models import ChatMessage
from app.schemas.chat import Lookup
from app.services import quick_plan
from app.services.follow_up import complete, place_before
from app.services.pyq_service import sharpen


def chat(question, answer="", **lookup):
    evidence = {"lookups": [lookup]} if lookup else None
    return [
        ChatMessage(role="user", content=question),
        ChatMessage(role="assistant", content=answer, evidence=evidence),
    ]


DBMS = chat("credits of dbms", tool="courses", course="dbms")


@pytest.mark.parametrize(
    ("before", "message", "expected"),
    [
        (DBMS, "syllabus of it", "syllabus of dbms"),
        (DBMS, "prerequisites?", "prerequisites of dbms"),
        (DBMS, "give pyqs on that", "pyqs on dbms"),
        (DBMS, "and os?", "credits of os"),
        (chat("who teaches daa", tool="timetable", course="daa", about="faculty"), "and os?", "who teaches os"),
        (chat("what's for lunch tomorrow"), "and dinner?", "what is for dinner tomorrow"),
        (chat("when is pongal", "Friday is a holiday (Pongal)."), "and republic day?", "when is republic day"),
        (chat("hi"), "and dinner?", "and dinner?"),
        (chat("hi"), "syllabus of it", "syllabus of it"),
        (DBMS, "explain normalization to me", "explain normalization to me"),
        ([], "syllabus of it", "syllabus of it"),
    ],
)
def test_a_follow_up_is_completed(before, message, expected):
    assert complete(message, before) == expected


def test_there_is_the_place_talked_about():
    history = [
        *chat("where is the library", tool="place", place="library"),
        *chat("is it open on sunday", tool="search"),
    ]
    assert place_before("how to go there from ab3", history) == {"tool": "place", "place": "library"}
    assert place_before("is there a bus", chat("hi")) is None


def test_the_next_class_is_of_the_class_talked_about():
    before = {"tool": "timetable", "programme": "ECE", "section": "B", "semester": 6}
    assert quick_plan.read("next class", before).programme == "ECE"
    mine = quick_plan.read("what is my next class", before)
    assert mine is None or mine.programme is None


def test_directions_are_no_lesson():
    asked = Lookup(tool="tutor", topic="walking from AB3 to the library")
    assert sharpen(asked, "how to go to library from ab3").tool == "search"


def test_misread_screenshots_are_not_quoted():
    assert _garbled("is . a 2cL vp Co VVIPICLLIUE UE IVCuUuIR Ww =")
    assert not _garbled("Select the Amrita network and enter your CMS password")
