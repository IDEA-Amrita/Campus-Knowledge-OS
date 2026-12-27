"""Answers that start from where the reader stands."""

import math
from datetime import datetime

import pytest

from app.ai import grounded_generator as grounded
from app.schemas.chat import Position
from app.services import place_service as places
from app.services import shuttle_service as shuttle

AB1, AB3, LIBRARY, MAIN_CANTEEN = (244, 237), (-336, -393), (-155, -175), (351, 282)
MORNING = datetime(2026, 12, 28, 11, 0)


def position(x: float, z: float, accuracy: float = 15) -> Position:
    across = places.METRES_PER_DEGREE * math.cos(math.radians(places.LATITUDE))
    return Position(
        latitude=places.LATITUDE - z / places.METRES_PER_DEGREE,
        longitude=places.LONGITUDE + x / across,
        accuracy=accuracy,
    )


def at(spot: tuple[float, float], accuracy: float = 15) -> places.Here:
    here = places.stand(position(*spot, accuracy))
    assert isinstance(here, places.Here)
    return here


def place(message: str, spot: tuple[float, float], accuracy: float = 15) -> str:
    found = places.asked_about(message, None, at(spot, accuracy))
    assert found and found.direct, message
    assert grounded.check(found.direct, found.direct, found.evidence).problem is None
    # The saved answer never holds the reader's coordinates.
    own = position(*spot)
    written = found.direct + "".join((item.source_url or "") + item.content for item in found.evidence)
    assert f"{own.latitude:.5f}" not in written and f"{own.longitude:.5f}" not in written
    return found.direct


def ride(message: str, spot: tuple[float, float], now: datetime = MORNING, accuracy: float = 15) -> str:
    found = shuttle.asked_about(message, None, now, False, at(spot, accuracy))
    assert found and found.direct, message
    assert grounded.check(found.direct, found.direct, found.evidence).problem is None
    return found.direct


def test_positions_that_say_nothing_are_not_used():
    assert "outside the campus" in places.stand(position(0, 9000))
    assert "outside the campus" in places.stand(position(0, 9000, 2500))
    assert "about 900 m" in places.stand(position(*AB3, 900))
    assert "about 5.0 km" in places.stand(position(*AB3, 5000))


def test_the_next_shuttle_leaves_from_the_closest_stop():
    text = ride("when is the next shuttle", AB3)
    assert "Swimming pool parking area" in text and "From the swimming pool" in text and "From AB1" not in text
    text = ride("when is the next shuttle", AB1)
    assert "Academic Block 1 parking area" in text and "From AB1" in text and "From the swimming pool" not in text
    assert "**4:40 PM**" in ride("last shuttle", AB3) and "**3:50 PM**" in ride("last shuttle", AB1)


def test_a_stop_in_between_has_both_ways_and_no_times_of_its_own():
    text = ride("next shuttle", LIBRARY)
    assert "**Library Junction**" in text and "No times are printed for Library Junction" in text


def test_a_shuttle_that_leaves_before_the_reader_gets_there_is_not_the_next_one():
    text = ride("next shuttle", MAIN_CANTEEN, datetime(2026, 12, 28, 11, 29))
    assert "the next shuttle is at **11:40 AM**" in text and "11:30 AM leaves too soon" in text
    assert "too soon" not in ride("next shuttle", MAIN_CANTEEN, datetime(2026, 12, 28, 11, 10))


def test_no_ride_to_the_stop_the_reader_is_at():
    assert "don't need the shuttle" in ride("shuttle to ab3", AB3)


def test_a_rough_position_names_both_stops():
    text = ride("next shuttle", (-190, -280), accuracy=120)
    assert "too rough" in text and "Library Junction" in text and "Swimming pool parking area" in text


def test_a_stop_named_in_the_question_wins():
    found = shuttle.asked_about("next shuttle from ab1", None, MORNING)
    assert found and not found.locate
    assert "closest to you" not in ride("next shuttle from ab1", AB3)


@pytest.mark.parametrize(
    "spot, name", [(AB3, "Academic Block 3"), (LIBRARY, "Central Library"), (AB1, "Block 1 (AB1)")]
)
def test_where_am_i(spot, name):
    assert name in place("where am i", spot).splitlines()[0]


def test_every_building_is_found_from_its_own_position():
    for one in places.campus().places.values():
        if one.x is None or one.z is None or one.at or one.id == "station":
            continue
        here = places.stand(position(one.x, one.z))
        assert isinstance(here, places.Here), one.id
        way = places.walk(here, one)
        assert way and way.metres <= 200, one.id


def test_the_closest_and_the_way_start_from_the_reader():
    lines = place("nearest canteen", AB3).splitlines()
    assert "IT Canteen" in lines[2]
    assert "Main Canteen" in place("canteens near me", AB1).splitlines()[2]
    text = place("how do i get to the library", AB3)
    assert text.startswith("From where you are") and "main gate" not in text
    assert "right by the Central Library" in place("how do i get to the library", LIBRARY)
    assert "to about 120 m" in place("how far is ab1", LIBRARY, 120)


@pytest.mark.parametrize(
    "message",
    [
        "nearest canteen",
        "where am i",
        "whats near me",
        "how do i get to the library",
        "how far is ab1",
        "how far am i from ab3",
    ],
)
def test_these_need_the_position(message):
    found = places.asked_about(message)
    assert found and found.locate and (found.direct or found.ask)


@pytest.mark.parametrize(
    "message",
    [
        "where is the library",
        "how to go from ab1 to ab3",
        "canteen near the library",
        "which hostels are there",
        "campus map",
    ],
)
def test_these_do_not(message):
    found = places.asked_about(message)
    assert found and not found.locate


def test_the_shuttle_schedule_does_not_need_it():
    for message in ("campus shuttle timings", "where does the shuttle stop", "shuttle tomorrow", "shuttle on sunday"):
        found = shuttle.asked_about(message, None, MORNING)
        assert found and not found.locate, message
    found = shuttle.asked_about("next shuttle", None, MORNING)
    assert found and found.locate
