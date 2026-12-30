"""Messages as students type them: with slips, without small words, in one word, or leaning on the message before."""

import re
from datetime import date, datetime, time
from types import SimpleNamespace

import pytest

from app.processing.common.text_dates import MONTH
from app.schemas.chat import Lookup
from app.services import plain_words, pyq_service, spelling, timetable_service, topics
from app.services.chat_service import _as_meant, _names_nobody
from app.services.question_parts import Meant, carried, in_the_hostel, kept, leaning, loose, named_last, typed
from app.services.vocabulary import Vocabulary

WORDS = Vocabulary(
    printed={"kernel": 40, "ramanujan": 12, "tortoise": 3},
    names=frozenset({"ramanujan", "velraj"}),
    courses=frozenset({"operating", "systems", "algorithms", "networks"}),
)
SHORT = {"os", "daa", "coa", "dbms"}


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("when is the last shutlte from ab2", "when is the last shuttle from ab2"),
        ("libary timngs tmrw", "library timings tomorrow"),
        ("show me the electivees", "show me the electives"),
        ("hstl rules", "hostel rules"),
        ("nextclass", "next class"),
        ("is my daa sir frree on friday", "is my daa sir free on friday"),
        ("what is todys date", "what is todays date"),
        ("mtech vli design", "mtech vlsi design"),
    ],
)
def test_slips_are_put_right(typed, meant):
    assert spelling.corrected(typed, WORDS, SHORT) == meant


@pytest.mark.parametrize(
    "typed",
    [
        "who is dr velrai",  # A name after a title is left to those who know the people.
        "velraj sir cabin",
        "kernel and tortoise",
        "naale class undo",
        "23CSE214 credits",
        "mail to someone@example.edu",
        "is the bus full",
    ],
)
def test_right_words_and_names_stay(typed):
    assert spelling.corrected(typed, WORDS, SHORT) == typed


@pytest.mark.parametrize(
    ("typed", "question"),
    [
        ("im asking when ghe winter holiday ends", "when the winter holiday ends"),
        ("wat are the electivees", "what are the electives"),
        ("adn who teaches os", "and who teaches os"),
        ("wher is teh canteen", "where is the canteen"),
    ],
)
def test_what_the_readers_get(typed, question):
    assert plain_words.plain(plain_words.opened(spelling.corrected(typed, WORDS, SHORT))) == question


def test_a_right_word_in_a_wrong_place_is_only_guessed():
    assert spelling.corrected("what tome is it", WORDS, SHORT) == "what tome is it"
    assert "what time is it" in list(spelling.guesses("what tome is it", WORDS, SHORT))
    assert "free slots today" in list(spelling.guesses("fee slots today", WORDS, SHORT))
    assert "free hostel" not in list(spelling.guesses("fee hostel", WORDS, SHORT))


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("bro can u tell me when it leaves pls", "when it leaves"),
        ("im asking when the winter holiday ends", "when the winter holiday ends"),
        ("btech ai and daya science", "btech ai and data science"),
    ],
)
def test_what_is_said_around_a_question(message, said):
    assert plain_words.opened(message).lower() == said


@pytest.mark.parametrize(
    ("message", "plain"),
    [
        ("tomorrow class is there?", "is there class tomorrow"),
        ("there atm in campus", "is there atm in campus"),
        ("how many questions there on deadlock", "how many questions are there on deadlock"),
        ("7 jan working?", "is 7 jan a working day"),
        ("working on 7th jan", "is 7th jan a working day"),
        ("library closes when", "when does library close"),
        ("10 marks for daa", "10 mark questions for daa"),
        ("who is my first class teacher tomorrow", "who takes my first class tomorrow"),
        ("imp topics in os", "important topics in os"),
        ("which electives can i take", "which electives can i take"),
    ],
)
def test_words_in_another_order(message, plain):
    assert plain_words.plain(message).rstrip(" ?") == plain


def test_a_time_from_now():
    now = datetime(2026, 12, 30, 14, 10)
    assert plain_words.from_now("free rooms after 1 hour", now) == "free rooms at 15:10"
    assert plain_words.from_now("free rooms after 5 pm", now) == "free rooms after 5 pm"


@pytest.mark.parametrize(
    ("text", "month"),
    [
        ("7 january", "jan"),
        ("7 janury", "jan"),
        ("2nd feburary", "feb"),
        ("sept 5", "sep"),
        ("10 marks", None),
        ("3 separate files", None),
        ("5 juniors", None),
        ("may i go", None),
        ("octopus", None),
    ],
)
def test_months(text, month):
    found = re.search(rf"\b{MONTH}\b", text)
    assert (found and found[1]) == month


@pytest.mark.parametrize(
    ("message", "question"),
    [
        ("library rules", "library rules"),
        ("ab1", "where is ab1"),
        ("tomorrow", "what do i have tomorrow"),
        ("friday", "what do i have on friday"),
        ("sem 4", "subjects of sem 4"),
        ("lost id card", "i lost my id card"),
        ("library closes when", None),
        ("clinic number", None),
        ("is there a swimming pool", None),
        ("how to get bonafide", None),
        ("os quiz tomorrow", None),
    ],
)
def test_a_topic_alone_is_a_question(message, question):
    assert topics.meant(message) == question


CLASSES = Meant("my classes tomorrow", things=("my classes tomorrow",), day="tomorrow")
OTHERS = Meant("cse a timetable tuesday", things=("cse a timetable",), day="tuesday")
COURSE = Meant("daa syllabus", things=("daa",), course="Design and Analysis of Algorithms")


@pytest.mark.parametrize(
    ("before", "message", "reading"),
    [
        (CLASSES, "who takes the first one", "who takes my first class tomorrow"),
        (OTHERS, "who takes the last one", "who takes the last class of cse a on tuesday"),
        (CLASSES, "the third class", "the third class tomorrow"),
        (Meant("ece sem 6 subjects", things=("ece sem 6",)), "labs", "labs in ece sem 6"),
        (Meant("when are cse a and cse b free", things=("cse b",), until="15:10", shown="today"), "after that", None),
        (COURSE, "most repeated ones", "most repeated questions of Design and Analysis of Algorithms"),
        (
            Meant("my next class", things=("my next class",), until="10:30", shown="today"),
            "after that",
            "my classes after 10:30 today",
        ),
    ],
)
def test_a_message_that_goes_on(before, message, reading):
    leans = leaning(message, SHORT)
    assert leans
    if reading:
        assert reading in carried(leans, before, SHORT)


@pytest.mark.parametrize("message", ["where is the library", "who teaches os", "hackforge last date"])
def test_a_message_that_stands_alone(message):
    assert leaning(message, SHORT) is None


def test_short_words_after_a_hostel_question():
    before = Meant("hostel rules", things=("hostel rules",))
    assert "hostel" in (in_the_hostel("visitors allowed", before) or "")
    assert in_the_hostel("visitors allowed", COURSE) is None


def test_the_course_named_at_the_end():
    (listed,) = named_last("syllabus and pyqs os")
    assert listed.questions == ("syllabus of os", "pyqs of os")
    assert not list(named_last("canteen menu and library timings"))


@pytest.mark.parametrize(
    "name",
    ["btech ai and data science sem 3", "automation and robotics semester 4", "minor in ai and ml"],
)
def test_the_name_of_a_degree_is_not_divided(name):
    assert " and " not in kept(name, ())
    assert loose(kept(name, ())) == name


def _turn(question: str, answer: str, **evidence) -> list[SimpleNamespace]:
    asked = SimpleNamespace(role="user", content=question, evidence=None)
    return [asked, SimpleNamespace(role="assistant", content=answer, evidence=evidence)]


def test_he_needs_a_name():
    assert _names_nobody("is he free at 3", [])
    assert _names_nobody("where does he sit", _turn("toc teacher", "No class timetable has it."))
    assert not _names_nobody("is he free at 3", _turn("who teaches os", "It is taught by **Dr. A Velraj**."))
    assert not _names_nobody("my friend is sick, can he write the exam later", [])
    assert not _names_nobody("who teaches os", [])


def test_the_conversation_is_read_without_its_slips():
    history = _turn("libary timngs", "I read this as \u201clibrary timings\u201d.\n\nIt is open.")
    assert _as_meant(history, 0, WORDS, SHORT).content == "library timings"  # type: ignore[arg-type]
    assert history[0].content == "libary timngs"


def test_more_goes_on_with_the_same_list():
    first = _turn("os pyqs", "These are 2 of 5", asked="os pyqs", questions=["1", "2"])
    second = _turn("more", "These are 2 more", asked="os pyqs", questions=["3", "4"])
    assert pyq_service.more_of("more", [*first, *second]) == ("os pyqs", {"1", "2", "3", "4"})
    assert pyq_service.more_of("more", _turn("library timings", "It is open.")) is None
    assert pyq_service.more_of("library timings", first) is None


@pytest.mark.parametrize(
    ("message", "plain"),
    [
        ("is he free tomorrow 2pm", "is he free tomorrow at 2pm"),
        ("classes monday 14:00", "classes monday at 14:00"),
        ("is he free between 2 and 4 on monday", "is he free after 14:00 before 16:00 on monday"),
        ("any room free from 10 to 12", "any room free after 10:00 before 12:00"),
        ("am i free 2-4pm", "am i free after 14:00 before 16:00"),
        ("rooms free 8 to 10 pm", "rooms free after 20:00 before 22:00"),
        ("which rooms are free till 11", "which rooms are free before 11"),
        # Not every number is a time.
        ("unit 2 to 4 of os", "unit 2 to 4 of os"),
        ("which class is free after 2 hours", "which class is free after 2 hours"),
        ("notes from 5 to 9 pm", "notes from 5 to 9 pm"),
    ],
)
def test_times_without_small_words(message, plain):
    assert plain_words.plain(message) == plain


@pytest.mark.parametrize(
    ("text", "named", "left"),
    [
        ("is it open at 7 pm", ("at", time(19)), "is it open"),
        ("open till 20:00", ("till", time(20)), "open"),
        ("bus at 5 p.m. today", ("at", time(17)), "bus today"),
        ("library at 5 on saturday", ("at", time(17)), "library on saturday"),
        ("open at 7 o'clock", ("at", time(19)), "open"),
        ("gym at 6am", ("at", time(6)), "gym"),
        ("can i renew after 5 books", None, "can i renew after 5 books"),
        ("from 5 jan", None, "from 5 jan"),
        ("by 3 members", None, "by 3 members"),
    ],
)
def test_a_named_time(text, named, left):
    assert (plain_words.clock_in(text), plain_words.without_clock(text)) == (named, left)


@pytest.mark.parametrize(
    ("value", "clock"),
    [
        ("8pm", "20:00"),
        ("8", "08:00"),
        ("2", "14:00"),
        ("12 am", "00:00"),
        ("12pm", "12:00"),
        ("25", None),
        ("5:75", None),
    ],
)
def test_morning_and_evening(value, clock):
    assert Lookup.clock(value) == clock


@pytest.mark.parametrize(
    ("message", "at", "after", "before"),
    [
        ("who has class after 2pm", None, "14:00", None),
        ("free after 14:00 before 16:00", None, "14:00", "16:00"),
        ("is he free at 10.45", "10:45", None, None),
        ("class at 8pm", "20:00", None, None),
        ("free after 2 hours", None, None, None),
        ("my classes before 5 jan", None, None, None),
    ],
)
def test_the_limits_of_a_timetable(message, at, after, before):
    wanted = timetable_service.settle(Lookup(tool="timetable"), message, date(2026, 12, 30))
    assert (wanted.at, wanted.after, wanted.before) == (at, after, before)


def test_two_times_are_two_questions():
    listed = next(typed("is dr rao free at 2 or 3 on monday"))
    assert list(listed.questions) == ["is dr rao free at 2 on monday", "is dr rao free at 3 on monday"]
    assert not list(typed("is dr rao free between 2 and 4 on monday"))


def test_the_hour_of_a_person_goes_on():
    before = Meant("is dr rao free on friday slot 4", ("dr rao free",), None, ("dr rao",), "friday", None)
    assert "does dr rao have any class friday slot 4" in carried("does he have any class", before, SHORT)
    assert all("slot" not in one for one in carried("when does he have class", before, SHORT))


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("does he have any class? were not talking about cse g", "does he have any class"),
        ("i'm not asking about the mess, when is os", "when is os"),
        ("i didn't ask about cse g. when is my os class", "when is my os class"),
        ("we were not talking about that", "we were not talking about that"),
    ],
)
def test_what_is_not_meant_is_left_out(message, said):
    assert plain_words.opened(message) == said


def test_a_dropped_g_and_courses_of_other_departments():
    assert spelling.corrected("they are talkin about it", WORDS, SHORT) == "they are talking about it"
    assert spelling.corrected("daa lab marks", WORDS, set()) == "daa lab marks"


def test_the_typed_words_are_read_first():
    message = "is the shutlte bus there"
    assert spelling.corrected(message, WORDS, SHORT) != message
    assert next(iter(spelling.guesses(message, WORDS, SHORT))) == message


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("class after my next class", "what is my class after the next class"),
        ("what do i have after my next class", "what is my class after the next class"),
        ("whats the class after next", "what is my class after the next class"),
        ("next to next class", "what is my class after the next class"),
        ("after next week", "after next week"),
        ("hod of eee's number", "number of eee hod"),
        ("whats the name of my os sir", "who is my os sir"),
        ("name of the library", "name of the library"),
        ("im goin to the library now is it open", "is the library open now?"),
        ("i'm heading to the gym tomorrow, when does it close?", "when does the gym close tomorrow?"),
        ("i am going to ab3 now is there a shuttle", "is there a shuttle to ab3 now?"),
        ("i have to go to ab3 when is the next shuttle", "when is the next shuttle to ab3?"),
        ("tomorrow class is there?", "is there class tomorrow"),
        ("i am free is there class now", "i am free is there class now"),
    ],
)
def test_what_the_reader_is_doing_is_no_question(message, said):
    assert plain_words.plain(plain_words.opened(message)) == said


def test_a_known_abbreviation_can_still_be_a_slip():
    # "Cga" may be a course as well, so it is only a second reading.
    assert "minimum cgpa for minor" in list(spelling.guesses("minimum cga for minor", WORDS, {"cga"}))


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("wats the diff btw cse and aie", "wats the diff between cse and aie"),
        ("distance btw ab1 and ab3", "distance between ab1 and ab3"),
        ("btw when is the exam and the quiz", "btw when is the exam and the quiz"),
        ("btw is the library open", "btw is the library open"),
    ],
)
def test_by_the_way_and_between(message, said):
    assert plain_words._BTW.sub("between", message) == said


def test_an_hour_from_now_at_night():
    assert plain_words.from_now("free rooms after 1 hour", datetime(2026, 12, 31, 1, 26)) == "free rooms at 2:26 am"
    assert plain_words.from_now("free rooms after 1 hour", datetime(2026, 12, 31, 14, 10)) == "free rooms at 15:10"
