from datetime import datetime

import pytest

from app.services import shuttle_service

MORNING = datetime(2026, 12, 28, 11, 0)
EVENING = datetime(2026, 12, 28, 16, 0)


def ask(message: str, now: datetime = MORNING, previous: dict | None = None) -> str:
    found = shuttle_service.asked_about(message, previous, now)
    assert found and found.direct, message
    return found.direct


def test_the_stored_times_are_those_of_the_poster() -> None:
    first, last = shuttle_service.schedule().ways
    assert (len(first), len(last)) == (18, 19)
    assert last[:-1] == first
    assert last[-1].isoformat() == "16:40:00"
    assert first == sorted(first)


def test_the_next_shuttle() -> None:
    both = ask("when is the next shuttle")
    assert "**11:30 AM**, then 11:40 AM and 12:20 PM" in both
    assert both.count("11:30") == 1
    evening = ask("next shuttle", EVENING)
    assert "3:50 PM, which is over" in evening
    assert "**4:40 PM**, which is the last one" in evening


def test_the_way_follows_from_the_stops() -> None:
    assert "From AB1" in ask("bus from ab1 to ab3")
    assert "From the swimming pool" in ask("shuttle from asb to ab1")
    assert "No times are printed for Library Junction" in ask("shuttle from library to ab3")


def test_first_last_and_a_time() -> None:
    assert "**4:40 PM**" in ask("last shuttle from ab3")
    after = ask("shuttle from ab1 after 3pm")
    assert "**3:40 PM**" in after
    assert "**3:00 PM**" not in after
    assert "**3:00 PM**" in ask("shuttle from ab1 at 3pm")
    assert "no shuttle after 5:00 PM" in ask("shuttle after 5")


def test_the_whole_schedule_and_the_stops() -> None:
    assert ask("campus shuttle timings").count("\n|") == 21
    assert ask("shuttle tomorrow").count("\n|") == 21
    assert "ASB Junction" in ask("where does the shuttle stop")
    assert "no stop named after Main Canteen" in ask("shuttle to main canteen")


def test_it_runs_every_day() -> None:
    sunday = ask("does the shuttle run on sunday")
    assert "runs every day" in sunday and "first at **9:35 AM**, last at **4:40 PM**" in sunday
    assert "|" not in sunday
    assert "runs every day" in ask("shuttle timings on sunday") and "|" in ask("shuttle timings on sunday")
    assert "the last shuttle is at" in ask("last shuttle on sunday")
    assert "every day" not in ask("next shuttle")


def test_a_follow_up() -> None:
    before = {"tool": "shuttle"}
    assert "From the swimming pool" in ask("and from swimming pool?", previous=before)
    assert "**4:40 PM**" in ask("last one?", previous=before)


@pytest.mark.parametrize(
    "message",
    [
        "bus from gandhipuram",
        "when is last bus",
        "next bus to town",
        "bus to railway station",
        "bus fee",
        "what is dbms",
    ],
)
def test_other_buses_are_not_the_shuttle(message: str) -> None:
    assert shuttle_service.asked_about(message, None, MORNING) is None


def test_a_walk_between_stops_offers_the_ride() -> None:
    assert shuttle_service.offer("how to go to library from ab1") == [
        "When is the next shuttle from Academic Block 1 to Central Library?"
    ]
    assert shuttle_service.offer("where is ab1") == []


WALK = "is it better to walk from ab1 to ab3 or take the shuttle"


@pytest.mark.parametrize(
    ("message", "hour", "said"),
    [
        (WALK, 11, "Walking is quicker now"),
        (WALK, 23, "**Walk.**"),
        ("walk or shuttle to ab3", 23, "The last shuttle of the day"),
        ("walk or shuttle from the main gate to ab1", 11, "no stop named after"),
    ],
)
def test_walk_or_shuttle(message, hour, said):
    found = shuttle_service.or_walk(message, MORNING.replace(hour=hour, minute=0))
    assert found and said in (found.direct or "") and found.evidence


def test_walk_or_shuttle_asks_for_the_start():
    noon = MORNING.replace(hour=12, minute=0)
    found = shuttle_service.or_walk("walk or shuttle to ab3", noon)
    assert found and found.ask and found.locate and found.choices
    assert shuttle_service.or_walk("should i take the bus or walk to the city", noon) is None
    assert shuttle_service.or_walk("how do i walk to ab3", noon) is None


def test_a_day_is_answered_with_every_day() -> None:
    for message in ("is the shuttle running tomorrow", "is there a shuttle on sunday"):
        assert ask(message).startswith("The shuttle runs every day, also on Sundays and holidays")


def test_walking_instead_after_the_shuttle() -> None:
    talked = {"tool": "shuttle"}
    found = ask("how much time to walk instead", MORNING, talked)
    assert "about 15 minutes on foot" in found and "fare" not in found
    assert "in 30 minutes" in found
    night = ask("how long is the walk", MORNING.replace(hour=1, minute=0), talked)
    assert "**9:35 AM**, then" in night  # And no "in 515 minutes".
