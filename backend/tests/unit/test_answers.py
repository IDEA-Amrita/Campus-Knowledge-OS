"""The checks that stand between a language model and the reader."""

import asyncio
from datetime import date
from uuid import uuid4

import pytest

from app.ai.grounded_generator import check
from app.processing.campus.exams import parse_exam_schedule
from app.processing.pipeline import is_lab
from app.schemas.chat import Lookup
from app.services import quick_plan
from app.services.lookup_service import current_semester
from app.services.programmes import course_named_in, course_score, match_programme, year_of_study
from app.services.search_service import Evidence
from app.services.timetable_service import settle
from app.workers.arq_settings import every


def source(content: str, page: int = 1) -> Evidence:
    return Evidence(uuid4(), "Timetable", page, None, content, None)


WEEK = source("Monday 11:35-13:15: Design and Analysis of Algorithms (23CSE211)")
EXAMS = source("17.08.2026 Monday 23CSE201", page=2)


@pytest.mark.parametrize(
    "answer",
    [
        "Monday, 11:35 to 13:15 [1]",
        "Monday, 11.35 am to 1:15 pm [1]",
        "23CSE211 and 23 CSE 211 are the same [1]",
        "On 17 August 2026 [2]",
        "On August 17th [2]",
        "On 17/08/2026 [2]",
    ],
)
def test_the_same_fact_in_another_form_is_accepted(answer):
    assert check(answer, "", [WEEK, EXAMS]).problem is None


def test_unusual_brackets_and_spaces_are_tidied():
    found = check("It is on 17\u202fAugust\u202f2026.\u30101\u2020L1\u3011", "", [EXAMS])
    assert found.problem is None
    assert found.text == "It is on 17 August 2026.[1]"


def test_a_forgotten_source_number_is_recovered_only_from_a_clear_source():
    hostel = source("Bring bedsheets, pillows and blanket; bucket and mug; hangers for drying clothes", page=3)
    found = check("You should bring bedsheets, pillows, a blanket, a bucket and hangers", "", [WEEK, hostel])
    assert found.problem is None
    assert [item.page for item in found.citations] == [3]
    assert check("The library opens early and closes after dinner", "", [WEEK, hostel]).problem


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("Monday at 12:35 [1]", "time"),
        ("23CSE212 is on Monday [1]", "course code"),
        ("The exam is on 18 August 2026 [2]", "date"),
        ("It is on Monday", "no source"),
        ("It is on Monday [7]", "no source"),
    ],
)
def test_facts_missing_from_the_sources_are_rejected(answer, problem):
    assert problem in check(answer, "", [WEEK, EXAMS]).problem


def test_an_amount_missing_from_the_sources_lowers_confidence():
    course = source("23CSE211; 4 credits")
    assert check("It has 4 credits [1]", "", [course]).exact
    assert not check("It has 5 credits [1]", "", [course]).exact


def test_sources_are_numbered_in_reading_order_and_unused_ones_left_out():
    checked = check("First [3]. Then [1, 3].", "", [WEEK, WEEK, EXAMS])
    assert checked.text == "First [1]. Then [2][1]."
    assert [item.page for item in checked.citations] == [2, 1]
    assert checked.citations[0].excerpt in EXAMS.content


def test_a_single_source_is_named_even_when_the_model_forgets():
    assert check("On Monday", "", [WEEK]).citations[0].number == 1


KNOWN = {
    "CSE": "B.TECH. COMPUTER SCIENCE AND ENGINEERING",
    "MEE": "B.TECH. MECHANICAL ENGINEERING",
    "MTECH-CYBER-SECURITY": "M.TECH CYBER SECURITY",
    "MSC-PHYSICS": "MSC PHYSICS",
}


@pytest.mark.parametrize(
    ("name", "degree", "code"),
    [
        ("cse", None, "CSE"),
        ("BTech CSE", None, "CSE"),
        ("computer science", None, "CSE"),
        ("mech", None, "MEE"),
        ("Cyber Security", "MTech", "MTECH-CYBER-SECURITY"),
        ("physics", "M.Sc", "MSC-PHYSICS"),
        ("astrology", None, None),
        (None, None, None),
    ],
)
def test_programme_names(name, degree, code):
    assert match_programme(name, KNOWN, degree) == code


@pytest.mark.parametrize("name", ["CSE", "B.Tech CSE", "Computer Science and Engineering"])
def test_a_missing_programme_is_not_replaced_by_a_longer_name(name):
    assert match_programme(name, {"CYS": "B.TECH. COMPUTER SCIENCE AND ENGINEERING(CYBER SECURITY)"}) is None


@pytest.mark.parametrize(
    ("message", "year"),
    [("mid term dates for 2nd year cse", 2), ("final-year exams", 4), ("2nd year sem 3", None), ("in 2 years", None)],
)
def test_year_of_study(message, year):
    assert year_of_study(message) == year


def test_a_short_course_name_is_found_in_the_message():
    names = [("Design and Analysis of Algorithms", "23CSE211"), ("Design & Analysis of Algorithms", "23CSE211")]
    names += [("Theory of Computation", "23CSE303"), ("Data Analytics", "A"), ("Data Yield", "B")]
    assert course_named_in("daa lab which day?", names) == "daa"
    assert course_named_in("who handles theory of computation", names) == "Theory of Computation"
    assert course_named_in("which day are the labs?", names) is None


FRIDAY = date(2026, 12, 25)


@pytest.mark.parametrize(
    ("message", "settled"),
    [
        ("free slots on friday?", {"weekdays": ["friday"], "free": True}),
        ("whats my first class tmrw", {"weekdays": ["saturday"]}),
        ("classes on mon and thurs", {"weekdays": ["monday", "thursday"]}),
        ("am i free at 3", {"at": "15:00", "free": True}),
        ("which sec has class in 5th hour wed", {"slot": 5, "all_sections": True, "weekdays": ["wednesday"]}),
        ("which ece sem 4 sections have labs", {"all_sections": True}),
        ("i mean which session after 2pm", {"all_sections": True, "weekdays": ["friday"], "semester": 4}),
        ("free elective timings", {}),
    ],
)
def test_plain_words_are_not_left_to_the_model(message, settled):
    before = {"tool": "timetable", "programme": "CSE", "semester": 4, "weekdays": ["friday"]}
    found = settle(Lookup(tool="timetable", programme="CSE"), message, FRIDAY, before)
    assert found.model_dump(exclude_defaults=True) == {"tool": "timetable", "programme": "CSE", **settled}


CSE_B = {"tool": "timetable", "programme": "CSE", "section": "B", "semester": 4}
SECTIONS = {"tool": "timetable", "programme": "CSE", "semester": 4, "all_sections": True, "after": "14:00"}


@pytest.mark.parametrize(
    ("message", "previous", "lookup"),
    [
        ("for cse b sem 4 which day they have lab classes?", None, {**CSE_B, "labs_only": True}),
        ("daa lab which day?", CSE_B, {**CSE_B, "course": "daa", "labs_only": True}),
        ("for cseb sem 4", {**CSE_B, "section": "C", "course": "daa"}, {**CSE_B, "course": "daa"}),
        ("how can i contact our pfl faculty", CSE_B, {**CSE_B, "course": "pfl", "about": "contact"}),
        ("any lab that day?", {**CSE_B, "weekdays": ["friday"]}, {**CSE_B, "weekdays": ["friday"], "labs_only": True}),
        ("cse g??", SECTIONS, {**CSE_B, "section": "G", "after": "14:00"}),
        ("mid term dates for 2nd year cse", None, {"tool": "exams", "programme": "CSE", "exam_type": "midterm"}),
        ("How many credits is 23CSE203?", None, {"tool": "courses", "course": "23CSE203"}),
        (
            "What are the prerequisites of 19CSE213?",
            CSE_B,
            {"tool": "courses", "course": "19CSE213", "about": "prerequisites"},
        ),
    ],
)
def test_a_plain_question_needs_no_language_model(message, previous, lookup):
    assert quick_plan.read(message, previous).model_dump(exclude_defaults=True) == lookup


@pytest.mark.parametrize(
    "message",
    ["what is cse", "is cse a good branch", "wifi password", "mess timings on monday", "os exam",
     "which bus goes to Gandhipuram?", "mtech ai 2026 machine learning books", "labs on monday", "credits"],
)  # fmt: skip
def test_anything_else_goes_to_the_language_model(message):
    assert quick_plan.read(message, None) is None


async def test_periodic_work_survives_an_error():
    calls, enough = [], asyncio.Event()

    async def fails(ctx):
        calls.append(ctx)
        if len(calls) == 3:
            enough.set()
        raise ValueError

    task = asyncio.create_task(every(0, fails, {}))
    await asyncio.wait_for(enough.wait(), 5)
    task.cancel()


@pytest.mark.parametrize(
    "wanted", ["23CSE211", "23 cse 211", "daa", "Design and Analysis of Algorithms", "analysis of algorithms"]
)
def test_course_names(wanted):
    assert course_score(wanted, "23CSE211", "Design and Analysis of Algorithms") >= 0.7


def test_another_course_does_not_match():
    assert course_score("Operating Systems", "23CSE211", "Design and Analysis of Algorithms") == 0


def test_a_discussion_hour_in_a_lab_room_is_not_a_lab():
    assert is_lab("Operating Systems (Lab)")
    assert is_lab("Digital Systems Laboratory")
    assert not is_lab("Design and Analysis of Algorithms \u2013 Discussion Hour PG Lab")
    assert not is_lab("Labour Law")


@pytest.mark.parametrize(
    ("today", "semester"),
    [(date(2026, 8, 1), 5), (date(2026, 12, 25), 6), (date(2027, 3, 1), 6), (date(2027, 7, 1), 7)],
)
def test_current_semester(today, semester):
    assert current_semester(2024, today) == semester


def test_exam_rows_need_a_title_that_names_one_batch():
    page = "Slot 3: 02.00 PM to 04.00 PM\nDate & Day: 17.08.2026 Monday Slot 3 | CSE/AIE: 23CSE201 Data Structures | EEE: -"
    title = "Exam Schedule 2026-2027 · 2025 Admissions · B.Tech · Midterm"
    (row,) = parse_exam_schedule([page], title, {1})
    assert row["exam_date"] == date(2026, 8, 17)
    assert row["programmes"] == ["AIE", "CSE"]
    assert row["session"] == "Slot 3, 02.00 PM to 04.00 PM"
    assert row["from_scan"]
    assert parse_exam_schedule([page], "Exam Schedule 2026-2027") == []


@pytest.mark.parametrize(
    ("message", "lookup"),
    [
        ("toc syllabus", {"tool": "courses", "course": "toc", "about": "syllabus"}),
        ("os textbook for cse 2023",
         {"tool": "courses", "course": "os", "programme": "CSE", "regulation_year": 2023, "about": "textbooks"}),
        ("unit 3 of machine learning", {"tool": "courses", "course": "machine learning", "unit": 3, "about": "syllabus"}),
        ("evaluation pattern of 23cse301", {"tool": "courses", "course": "23CSE301", "about": "evaluation"}),
        ("daa textbook mechanical 2023",
         {"tool": "courses", "course": "daa", "programme": "MEE", "regulation_year": 2023, "about": "textbooks"}),
        ("professional electives in cse 2023",
         {"tool": "courses", "programme": "CSE", "regulation_year": 2023, "course_type": "PE"}),
        ("which sem is dbms in", {"tool": "courses", "course": "dbms"}),
        ("total credits in sem 5 cse", {"tool": "courses", "programme": "CSE", "semester": 5}),
    ],
)  # fmt: skip
def test_curriculum_questions_need_no_language_model(message, lookup):
    assert quick_plan.read(message, None).model_dump(exclude_defaults=True) == lookup


@pytest.mark.parametrize(
    ("asked", "name"),
    [("microcontroller", "Microcontrollers & Interfacing"), ("blockchain", "Block Chain and its Applications")],
)
def test_word_forms_still_find_the_course(asked, name):
    assert 0.7 <= course_score(asked, None, name) < 0.95
    assert course_score(asked, None, "Software Project Management") == 0


@pytest.mark.parametrize(
    ("message", "lookup"),
    [
        ("which course teaches deadlocks", {"tool": "courses", "topic": "deadlocks"}),
        (
            "Which subject covers dynamic programming in cse?",
            {"tool": "courses", "topic": "dynamic programming", "programme": "CSE"},
        ),
        ("in which course is recursion taught", {"tool": "courses", "topic": "recursion"}),
        (
            "can i take blockchain without cryptography",
            {"tool": "courses", "course": "blockchain", "about": "prerequisites"},
        ),
        ("final year project credits cse", {"tool": "courses", "course": "final year project", "programme": "CSE"}),
        ("any new circulars?", {"tool": "notices"}),
        ("show me the latest notices", {"tool": "notices"}),
        ("upcoming deadlines", {"tool": "notices"}),
    ],
)
def test_whole_questions_with_one_shape(message, lookup):
    assert quick_plan.read(message, None).model_dump(exclude_defaults=True) == lookup


@pytest.mark.parametrize(
    "message",
    [
        "last date for supplementary registration",
        "is there a notice about buses",
        "when does course registration close for btech 2024",
        "what are the deadlines for elective change",
    ],
)
def test_questions_about_one_notice_need_a_search(message):
    assert quick_plan.read(message, None) is None


def test_times_printed_without_a_space_are_read():
    bus = Evidence(
        uuid4(), "Bus routes", 1, None, "All the buses will start @ 07.15AM and leave the campus@05.00PM .", None
    )
    assert check("Buses start at 7:15 AM and leave at 5:00 PM [1]", "", [bus]).problem is None
    assert check("Buses start at 7:45 AM [1]", "", [bus]).problem


def test_course_questions_in_other_words():
    for message, about in (("references for 22AIE201", "textbooks"), ("what do they teach in 23MEE301", "syllabus")):
        found = quick_plan.read(message, None)
        assert found.about == about and found.course == message.split()[-1]


@pytest.mark.parametrize(
    ("message", "lookup"),
    [
        ("which all electives are there in sem 5 for cse students?", {"programme": "CSE", "semester": 5}),
        ("electives related to networking and vision", {"topic": "networking and vision"}),
        ("electives in cyber security and data science", {"topic": "cyber security and data science"}),
        ("electives in ai", {"topic": "ai"}),
        ("what are the free electives available", {"course_type": "NPE"}),
    ],
)
def test_lists_of_electives_need_no_language_model(message, lookup):
    expected = {"tool": "courses", "course_type": "PE", **lookup}
    assert quick_plan.read(message, None).model_dump(exclude_defaults=True) == expected


@pytest.mark.parametrize(
    "message",
    ["is 23CSE335 an elective", "last date for elective change", "can i take blockchain elective with networks"],
)
def test_other_elective_questions_are_not_lists(message):
    found = quick_plan.read(message, None)
    assert found is None or not found.course_type
