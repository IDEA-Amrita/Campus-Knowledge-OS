"""The checks that stand between a language model and the reader."""

import asyncio
from datetime import date, time
from uuid import uuid4

import pytest

from app.ai import grounded_generator
from app.ai.grounded_generator import check
from app.models import ExamEntry
from app.processing.campus.exams import parse_exam_schedule
from app.processing.pipeline import is_lab
from app.schemas.chat import Lookup
from app.services import currency, lookup_service, quick_plan, search_service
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
        (
            "i mean which session after 2pm",
            {"all_sections": True, "weekdays": ["friday"], "semester": 4, "after": "14:00"},
        ),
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
     "which bus goes to Gandhipuram?", "mtech ai 2026 machine learning books", "credits"],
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


@pytest.mark.parametrize(
    ("title", "room", "ends", "lab"),
    [
        ("Operating Systems (Lab)", None, "10:30", True),
        ("Digital Systems Laboratory", None, "10:30", True),
        ("User Interface Design", "AB3 - HW Lab", "11:20", True),
        ("Operating Systems", "HW Lab", "09:40", False),
        ("Design and Analysis of Algorithms \u2013 Discussion Hour", "PG Lab", "11:20", False),
        ("Labour Law", None, "09:40", False),
    ],
)
def test_a_lecture_or_discussion_hour_in_a_lab_room_is_not_a_lab(title, room, ends, lab):
    entry = {"title": title, "room": room, "starts_at": time(8, 50), "ends_at": time.fromisoformat(ends)}
    assert is_lab(entry) is lab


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


@pytest.mark.parametrize(
    ("message", "lookup"),
    [
        ("when is midterm", {"tool": "exams", "exam_type": "midterm"}),
        ("exam dates", {"tool": "exams"}),
        ("when are my end sem exams?", {"tool": "exams", "exam_type": "end_semester"}),
        ("my timetable", {"tool": "timetable"}),
        ("who is my class advisor", {"tool": "timetable", "about": "contact"}),
        ("how are exams graded", None),
        ("exam rules", None),
    ],
)
def test_short_questions_are_about_the_reader(message, lookup):
    found = quick_plan.read(message, None)
    assert (found and found.model_dump(exclude_defaults=True)) == lookup


@pytest.mark.parametrize(
    ("title", "address", "year"),
    [
        ("NSS Special Camp 2025", None, 2025),
        ("Even Semester 2026-2027", None, 2026),
        ("Dress Code", "https://x.edu/2024/Circular/a.pdf", 2024),
        ("Exam Schedule 2026-2027 \u00b7 2023 Admissions", "https://x.edu/2026/a.pdf", 2026),
        ("B. Tech-2019 REGULATIONS", "https://x.edu/a.pdf", None),
        ("Library rules", "https://x.edu/a_2019.pdf", None),
    ],
)
def test_the_year_a_document_is_from(title, address, year):
    assert currency.year_of(title, address) == year


def test_exams_that_are_over_are_not_announced():
    def said(today):
        exam = ExamEntry(
            exam_date=date(2026, 8, 17), session="", course="OS", batch_year=2024, exam_type="midterm", from_scan=False
        )
        return lookup_service._say_exams([(None, [exam])], today)

    assert " is on " in said(date(2026, 8, 1)) and " was on " in said(date(2026, 12, 1))


@pytest.mark.parametrize(
    ("message", "plain"),
    [
        ("library timing", True),
        ("how many books can i borrow", True),
        ("what are the hostel rules", True),
        ("hi", False),
        ("is computer networks hard", False),
        ("who is the warden", False),
        ("cse b free slots", False),
        ("what about that", False),
    ],
)
def test_which_questions_are_searched_for_as_they_are(message, plain):
    assert quick_plan.is_plain_search(message) is plain


@pytest.mark.parametrize(
    "message",
    ["minimum credits to graduate", "how many credits do i need to complete btech cse", "total credits for the degree"],
)
def test_credits_of_a_degree(message):
    found = quick_plan.read(message, None)
    assert found and found.about == "total_credits"


def test_the_name_of_the_university_does_not_steer_the_search():
    asked = "How do I get a transcript at Amrita Vishwa Vidyapeetham, Coimbatore?"
    assert search_service.plain_query(asked) == "How do I get a transcript?"
    assert search_service.plain_query("Amrita Vishwa Vidyapeetham") == "Amrita Vishwa Vidyapeetham"
    assert search_service.plain_query("bus to Coimbatore railway station") == "bus to Coimbatore railway station"


@pytest.mark.parametrize(
    ("body", "noise"),
    [
        (""","i"* r. -,, I / f-:'-, t*.} ,,,{", *llu, i1 .r',,, "{,*r. n; :; '.i '*l ,l""", True),
        ("A\nDress Code/: ba\nUF | yy re | OQ ww | M\nmam | S | as\n(i = ] / a", True),
        ("PO/PSO: CO1 | PO1: 2 | PO2: 2 | PSO1: 2", False),
        ("7 | CSE | Dr. S. Padmavathi | s_p@cb.amrita.edu | A: B", False),
        ("All students must follow the dress code in the academic areas.", False),
    ],
)
def test_scanner_marks_are_not_passages(body, noise):
    assert search_service.is_noise(f"Title\n{body}") is noise


@pytest.mark.parametrize(
    ("message", "course"),
    [
        ("is computer networks hard", "computer networks"),
        ("how hard is machine learning?", "machine learning"),
        ("is operating systems easy or hard", "operating systems"),
        ("is it hard to get hostel", None),
        ("when is the exam", None),
    ],
)
def test_asking_how_hard_a_course_is(message, course):
    assert quick_plan.course_judged(message) == course


def test_a_quotation_is_the_part_that_fits():
    item = source("Title\n" + "Nothing here.\n" * 60 + "Visitors leave at 18:00.\nAsk the warden.")
    assert "18:00" in grounded_generator.quotation(item, "when do visitors leave")


def test_electives_for_next_semester_are_a_list():
    found = quick_plan.read("which electives can i take next sem", None)
    assert found and found.model_dump(exclude_defaults=True) == {"tool": "courses", "course_type": "PE"}


def test_the_textbook_a_class_follows():
    found = quick_plan.read("which textbook do we follow for machine learning", None)
    assert found and (found.course, found.about) == ("machine learning", "textbooks")


@pytest.mark.parametrize(
    "message", ["is concurrent programming an elective", "Is concurrent programming a core course?"]
)
def test_whether_a_course_is_an_elective(message):
    found = quick_plan.read(message, None)
    assert found and found.course == "concurrent programming"


@pytest.mark.parametrize("line", ["TOTAL CREDITS 160", "Total Credits: 160", "Total credits ( Sem 1 to 8) 160"])
def test_the_grand_total_of_a_handbook(line):
    found = lookup_service._GRAND_TOTAL.search(line)
    assert found and found[1] == "160"


def test_what_to_know_before_a_course():
    found = quick_plan.read("what should i know before 23ECE211", None)
    assert found and (found.course, found.about) == ("23ECE211", "prerequisites")
