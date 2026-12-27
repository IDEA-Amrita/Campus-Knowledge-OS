import json
import math
import re
from pathlib import Path

import pytest

from app.ai import grounded_generator as grounded
from app.services import place_service as places

DATASETS = Path(__file__).parents[3] / "evaluation" / "datasets"


def answer(message, previous=None):
    found = places.asked_about(message, previous)
    assert found is not None, message
    checked = grounded.check(found.direct, found.direct, found.evidence)
    assert checked.problem is None, message
    return checked.text


def test_every_place_is_complete():
    known = places.campus()
    for place in known.places.values():
        assert place.at is None or place.at in known.places
        assert all(source in known.sources for source in place.src)
        assert all(address.startswith("https://") for _, address in known.sources.values())
        assert not place.where.endswith(".")
        # Its own name finds it, and each offered question is understood.
        assert f"**{place.name}**" in answer(f"where is {place.aka[0]}")
        for choice in places.asked_about(f"where is {place.aka[0]}").choices:
            if choice.startswith(("How do I walk", "What is near")):
                assert places.asked_about(choice), choice


def test_every_building_can_be_reached_from_the_main_gate():
    for place in places.campus().places.values():
        if place.x is not None and place.id not in ("gate", "station"):
            way = places.walk(places.campus().places["gate"], place)
            straight = math.dist(places.campus_spot("gate"), places.campus_spot(place.id))
            assert way is not None, place.id
            # Both ends are the middle of a building, up to 95 m from the path.
            assert straight - 190 <= way.metres <= straight * 2.5 + 190, place.id


@pytest.mark.parametrize(
    "message",
    [
        "where is the library?",
        "hi im a new student, wheres the libary",
        "Where's the central library located",
        "library location",
        "which block is the library in",
    ],
)
def test_the_library_is_beside_the_ece_block(message):
    text = answer(message)
    assert "next to Academic Block 2" in text and "ECE" in text and "From the main gate it is about" in text


def test_blocks_are_understood_however_they_are_written():
    for name in ("ab2", "AB-2", "AB II", "academic block-II", "Academic Block 2", "ab two"):
        assert "**Academic Block 2 (AB2)**" in answer(f"where is {name}")


def test_a_way_names_its_ends_and_its_length():
    text = answer("how do i go from main gate to academic block 3")
    assert text.startswith("From the main gate to Academic Block 3") and "Academic Block 2" in text
    assert "to the Main Canteen" in answer("im in ab1, how do i reach the main canteen").splitlines()[0]
    assert answer("ab1 to ab4").startswith("From Academic Block 1 to Academic Block 4")
    found = places.asked_about("library to ab3")
    assert any(item.source_url.endswith("?from=central-library&to=ab-3") for item in found.evidence)


def test_the_nearest_ones_come_first():
    assert re.search(r"\*\*(.+?)\*\*", answer("nearest atm to ab2"))[1] == "Dhanlaxmi Bank ATM"
    assert re.search(r"\*\*(.+?)\*\*", answer("im in ab3 where is the nearest canteen"))[1].startswith("IT Canteen")
    girls = answer("list of girls hostels")
    assert "Gargi" in girls and "Savithri" in girls and "Vasishta" not in girls.split("See them")[0].split("[1]")[0]


def test_a_room_number_gives_its_floor():
    found = places.asked_about("where is C304")
    assert "second floor" in found.direct and "Where is C-304 in AB3?" in found.choices
    assert "Academic Block 3 (AB3) is on the **second floor**" in answer("ab3", found.noted)
    assert "ID card" in answer("where is c-304 in ab1") and "ID card" not in answer("where is c304 in ab3")
    assert "**ground floor**" in answer("which floor is W102 in ab1")


def test_a_follow_up_keeps_the_place():
    noted = places.asked_about("where is ab3").noted
    assert answer("how do i go there from the library", noted).startswith(
        "From the Central Library to Academic Block 3"
    )
    assert "Common Amenities Complex" in answer("what about the clinic", noted)
    assert places.asked_about("how do i go there", {"tool": "canteen"}) is None


@pytest.mark.parametrize(
    "message",
    [
        "what is ai",
        "tell me about ece",
        "how to get bonafide certificate",
        "where is my class tomorrow",
        "where is the dbms class of cse b",
        "where can i get biriyani",
        "library timings",
        "library",
        "where is ab5",
        "where can i find old question papers of dbms",
        "which hostel has the best food",
        "is there any class in ab2 now",
    ],
)
def test_other_questions_are_left_alone(message):
    assert places.asked_about(message) is None


def test_no_question_of_the_other_benchmarks_is_taken():
    for file in DATASETS.glob("*.json"):
        if file.name != "place_benchmark.json":
            for item in json.loads(file.read_text(encoding="utf-8")):
                assert places.asked_about(item.get("query") or "") is None, item


def test_a_longer_question_hands_the_places_to_the_writer():
    evidence = places.mentioned("my parents are coming by car tomorrow and are old, where can they park and stay")
    assert "Amrita Guest House" in evidence[0].content and "Visitors' car parking" in evidence[0].content
    assert "Guest House" in answer("where can my parents stay")
    assert places.mentioned("explain the syllabus of ece") == []
