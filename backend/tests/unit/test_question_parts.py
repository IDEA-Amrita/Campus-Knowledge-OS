"""Messages with several questions: how they are divided, and which answers are put together."""

import re

import pytest

from app.schemas.chat import Answer
from app.services import local_words, question_parts, several
from app.services.question_parts import Meant


def texts(message: str) -> list[str]:
    return [piece.text for piece in question_parts.split(message)]


@pytest.mark.parametrize(
    ("message", "parts"),
    [
        ("when is the os quiz and what's for lunch", ["when is the os quiz", "what's for lunch"]),
        (
            "who is my class advisor, when is the mid sem and where is the library",
            ["who is my class advisor", "when is the mid sem", "where is the library"],
        ),
        ("What is on Monday? And who teaches DAA?", ["What is on Monday?", "who teaches DAA?"]),
        ("1. when is pongal\n2. is the library open", ["when is pongal", "is the library open"]),
        (
            "hi, when is the next shuttle and also what is the bus fee",
            ["when is the next shuttle", "what is the bus fee"],
        ),
        # One question each.
        ("which room is free and has a projector", ["which room is free and has a projector"]),
        ("if i fail in os, what should i do", ["if i fail in os, what should i do"]),
        ("what is deadlock? explain", ["what is deadlock? explain"]),
        ("who teaches daa and os", ["who teaches daa and os"]),
        ("syllabus of design and analysis of algorithms", ["syllabus of design and analysis of algorithms"]),
    ],
)
def test_the_questions_of_a_message(message, parts):
    assert texts(message) == parts


def test_a_statement_goes_with_the_question_after_it():
    (one,) = question_parts.split("I have the os quiz tomorrow, what should I study")
    assert (one.preface, one.text) == ("I have the os quiz tomorrow", "what should I study")
    (one,) = question_parts.split("i want to meet the os teacher, where is their cabin")
    assert one.preface == "i want to meet the os teacher"
    # A wish that the next question doesn't lean on is a question of its own.
    assert len(question_parts.split("i want to meet the os teacher and what is for lunch")) == 2


def test_the_and_inside_a_name_joins_nothing():
    kept = question_parts.kept("teachers of design and analysis of algorithms and os", [("design", "analysis")])
    assert kept.count(" and ") == 1
    assert question_parts.loose(kept) == "teachers of design and analysis of algorithms and os"
    assert " and " not in question_parts.kept("where is the lost and found", [])


@pytest.mark.parametrize(
    ("message", "questions"),
    [
        ("timetable of cse a and b", ["timetable of cse a", "timetable of cse b"]),
        ("courses in semester 4 and 5", ["courses in semester 4", "courses in semester 5"]),
        (
            "syllabus of unit 1, 2 and 3 of os",
            ["syllabus of unit 1 of os", "syllabus of unit 2 of os", "syllabus of unit 3 of os"],
        ),
        ("mess menu for lunch and dinner", ["mess menu for lunch", "mess menu for dinner"]),
        ("os and daa teachers", ["os teachers", "daa teachers"]),
        ("holidays in january and march", ["holidays in january", "holidays in march"]),
        ("my classes today and tomorrow", ["my classes today", "my classes tomorrow"]),
        ("2 mark and 10 mark questions of os", ["2 mark questions of os", "10 mark questions of os"]),
    ],
)
def test_one_question_for_each_thing(message, questions):
    found = next(iter(question_parts.typed(message, ["os", "daa"])))
    assert list(found.questions) == questions


@pytest.mark.parametrize(
    ("message", "questions"),
    [
        ("phone number of security and ambulance", ["phone number of security", "phone number of ambulance"]),
        ("who is the dean and the principal", ["who is the dean", "who is the principal"]),
        ("syllabus of os and textbooks", ["syllabus of os", "textbooks of os"]),
    ],
)
def test_things_without_a_form_of_their_own(message, questions):
    assert questions in [list(one.questions) for one in question_parts.untyped(message)]


@pytest.mark.parametrize(
    "message",
    [
        "which is closer to ab3, the library or the canteen",
        "does os have more credits than daa and coa",
        "date and venue of hackforge",
    ],
)
def test_a_choice_is_never_cut_apart(message):
    assert not list(question_parts.untyped(message))


def test_a_comparison_can_be_read_side_by_side():
    found = [list(one.questions) for one in question_parts.each_of("difference between cgpa and sgpa")]
    assert ["cgpa", "sgpa"] in found and ["what is cgpa", "what is sgpa"] in found
    assert not list(question_parts.each_of("difference between process and thread"))  # That is for a tutor.


@pytest.mark.parametrize(
    ("before", "part", "reading"),
    [
        (Meant("who teaches daa", ("daa",)), "what is its syllabus", "what is daa syllabus"),
        (Meant("where is the library", ("library",)), "is it open now", "is library open now"),
        (Meant("is 15 january a holiday"), "what about 26 january", "is 26 january a holiday"),
        (Meant("which semester has ml"), "which has cn", "which semester has cn"),
        (Meant("is the library open on pongal"), "on sunday", "is the library open on sunday"),
        (Meant("is there a bus to gandhipuram"), "to ukkadam", "is there a bus to ukkadam"),
        (Meant("syllabus of os", ("os",)), "textbooks", "textbooks of os"),
        (
            Meant("what are my classes tomorrow", day="tomorrow"),
            "what is the mess menu",
            "what is the mess menu tomorrow",
        ),
        (
            Meant("who teaches os", ("os",), people=("dr. a. example",)),
            "what is his email",
            "what is dr. a. example's email",
        ),
        (
            Meant("i want to talk to the os teacher", ("os teacher",)),
            "where is their cabin",
            "where is os teacher cabin",
        ),
    ],
)
def test_what_a_later_question_leaves_out(before, part, reading):
    assert question_parts.carried(part, before)[0] == reading


def test_a_day_of_its_own_is_kept():
    meant = Meant("what are my classes tomorrow", day="tomorrow")
    assert all("tomorrow" not in one for one in question_parts.carried("mess menu on friday", meant))


@pytest.mark.parametrize(
    ("question", "things"),
    [
        ("who teaches daa", ["daa"]),
        ("where is the central library", ["central library"]),
        ("prerequisites of machine learning", ["machine learning"]),
        ("what classes does cse a have now", ["cse a"]),
        ("when is my next class", ["my next class"]),
        ("i missed the daa class", ["daa class", "daa"]),
    ],
)
def test_what_a_question_is_about(question, things):
    assert question_parts.thing(question)[: len(things)] == things


@pytest.mark.parametrize(
    ("first", "last", "day"),
    [
        ("my classes", "the mess menu tomorrow", "tomorrow"),
        ("what are my classes", "what is for lunch on friday?", "on friday"),
        ("my classes today", "the mess menu tomorrow", ""),  # It has a day of its own.
        ("who is my class advisor", "what is for lunch", ""),
        ("syllabus of os", "the mess menu tomorrow", ""),  # That is the same on every day.
        ("when is my next class", "the mess menu tomorrow", ""),
    ],
)
def test_a_day_for_both_questions(first, last, day):
    assert question_parts.shared_day(first, last) == day


def test_an_answer_that_covers_others():
    whole = "**Dr. A** teaches DAA on Monday at 09:40. [1]"
    assert question_parts.covers(whole, ["DAA is taught by **Dr. A**. [2]"])
    assert not question_parts.covers(whole, ["OS is taught by **Dr. B**. [2]"])


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("os quiz eppozha", ["when is os quiz"]),
        ("os quiz eppozha daa lab evide", ["when is os quiz", "where is daa lab"]),
        ("innu mess menu entha", ["what is today mess menu"]),
        ("canteen undo ippo", ["is canteen open now"]),
        ("daa aara padippikkunne", ["who teaches daa"]),
        ("when is the os quiz", []),
    ],
)
def test_question_words_of_the_region(message, said):
    assert local_words.clauses(message) == said


# ---------------------------------------------------------------------------------------------------------------------


class Told:
    """What made-up records know about one question."""

    def __init__(self, text: str | None, compared: bool = False, tool: str = "campus"):
        self.ready = (Answer(answer=text, intent="lookup", lookups=[{"tool": tool}]), []) if text else None
        self.locate = False
        self.compared = compared

    @property
    def answered(self) -> bool:
        return self.ready is not None


def records(known: dict[str, str | Told]):
    asked: list[str] = []

    async def ask(question, history):
        asked.append(question)
        said = known.get(re.sub(r"[?.!]", "", " ".join(question.lower().split())))
        return said if isinstance(said, Told) else Told(said)

    ask.asked = asked
    return ask


async def test_every_question_gets_its_answer():
    ask = records({"when is the os quiz": "On **31 December**.", "what is for lunch": "**Biriyani**."})
    parts = await several.read(ask, "when is the os quiz and what is for lunch", [])
    assert [part.known.ready[0].answer for part in parts] == ["On **31 December**.", "**Biriyani**."]


async def test_a_part_that_the_records_dont_know_stays_visible():
    ask = records({"when is the os quiz": "On **31 December**."})
    parts = await several.read(ask, "when is the os quiz and how does paging work", [])
    assert [part.known.answered for part in parts] == [True, False]
    assert parts[1].question == "how does paging work"


async def test_one_answer_that_says_it_all_is_kept():
    both = "**Dr. A** teaches OS and **Dr. B** teaches DAA."
    ask = records({"who teaches os and daa": both, "who teaches os": "**Dr. A**", "who teaches daa": "**Dr. B**"})
    parts = await several.read(ask, "who teaches os and daa", [], short=["os", "daa"])
    assert [part.known.ready[0].answer for part in parts] == [both]


async def test_an_answer_that_drops_one_of_the_things_is_not_kept():
    ask = records(
        {"who teaches os and daa": "**Dr. A**", "who teaches os": "**Dr. A**", "who teaches daa": "**Dr. B**"}
    )
    parts = await several.read(ask, "who teaches os and daa", [], short=["os", "daa"])
    assert [part.title for part in parts] == ["os", "daa"]


async def test_an_answer_that_compares_is_left_alone():
    ask = records({"credits of os and daa": Told("OS has more.", compared=True), "credits of os": "**4**"})
    parts = await several.read(ask, "credits of os and daa", [], short=["os", "daa"])
    assert len(parts) == 1 and ask.asked == ["credits of os and daa"]


async def test_help_with_what_a_statement_says():
    ask = records(
        {
            "i lost my id card": Told("Go to the **ID card section**.", tool="guide"),
            "who is my class advisor": "**Dr. A**",
        }
    )
    parts = await several.read(ask, "I lost my id card. Who is my class advisor", [])
    assert [part.known.ready[0].answer for part in parts] == ["Go to the **ID card section**.", "**Dr. A**"]


async def test_the_same_answer_is_given_once():
    ask = records({"what is cgpa": "**CGPA** and **SGPA**", "what is sgpa": "**CGPA** and **SGPA**"})
    parts = await several.read(ask, "what is cgpa and what is sgpa", [])
    assert len(parts) == 1


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("when is the os quiz", "When is the OS quiz?"),
        ("please show cse b timetable", "Show CSE B timetable"),
        ("section a", "Section A"),
        ("pyqs of daa please", "PYQs of DAA"),
        ("is ai hard", "Is AI hard?"),
    ],
)
def test_headings(text, title):
    assert several.titled(text, {"os", "daa"}) == title


def test_a_note_is_said_once():
    note = "This is the 2025 mess menu."
    parts = [Answer(answer=f"Menu for {meal}:\n\n- Rice\n\n{note}", intent="campus") for meal in ("lunch", "dinner")]
    joined, _ = several.together([("lunch", parts[0], []), ("dinner", parts[1], [])], set())
    assert (joined.answer or "").count(note) == 1 and (joined.answer or "").endswith(note)
    # A line that opens a list is no note.
    listed = Answer(answer="Mid term.\n\nThe other years:\n\n- First: May", intent="campus")
    joined, _ = several.together([("mid", listed, []), ("end", listed, [])], set())
    assert (joined.answer or "").count("The other years:") == 2


def test_questions_are_numbered_through():
    first = Answer(answer="1. What is a thread?\n2. What is paging?", questions=["a", "b"], intent="pyq")
    second = Answer(answer="1. What is a heap?", questions=["c"], intent="pyq")
    joined, _ = several.together([("os", first, []), ("daa", second, [])], {"os", "daa"})
    assert joined.answer == ("**OS**\n\n1. What is a thread?\n2. What is paging?\n\n**DAA**\n\n3. What is a heap?")
    assert joined.questions == ["a", "b", "c"]


CGPA = Meant("8.2 cgpa in percentage", ("cgpa",))


@pytest.mark.parametrize(
    ("before", "part", "reading"),
    [
        (Meant("min attendance", ("min attendance",)), "if im having 70", "is 70% attendance enough"),
        (CGPA, "is that first class", "is 8.2 cgpa first class"),
        (
            Meant("is 8.2 cgpa first class", earlier=("8.2 cgpa in percentage",)),
            "what about 7.4",
            "is 7.4 cgpa first class",
        ),
        (Meant("os end sem paper 2023", ("os",), "Operating Systems"), "mid sem ones", "os mid sem paper 2023"),
        (
            Meant("os mid sem paper 2023", ("os",), "Operating Systems"),
            "which topics come most",
            "important topics of Operating Systems",
        ),
        (
            Meant("cse a labs tomorrow", ("cse a",), day="tomorrow", earlier=("cse b labs tomorrow",)),
            "same time free",
            "when are cse b and cse a both free tomorrow",
        ),
        (Meant("minor in ai", ("minor in ai", "ai")), "which courses", "which courses in minor in ai"),
        (
            Meant("and when it ends", ("winter break",)),
            "so when do we come back",
            "so when do we come back after winter break",
        ),
    ],
)
def test_short_messages_that_go_on(before, part, reading):
    said = question_parts.leaning(part, {"os"}) or question_parts.of_a_day(part, before) or part
    assert question_parts.carried(said, before, {"os"})[0] == reading


def test_is_it_a_holiday_is_about_the_day_before():
    ugadi = Meant("when is ugadi", ("ugadi",))
    assert question_parts.of_a_day("is it a holiday", ugadi)
    assert question_parts.carried("is it a holiday", ugadi)[0] == "is ugadi a holiday"
    assert question_parts.of_a_day("is it a holiday", Meant("who teaches daa", ("daa",))) is None
