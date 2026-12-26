"""Reading notices and telling versions apart. The texts are shortened from real circulars of the campus."""

from datetime import date, time

import pytest

from app.ai.notice_reader import grounded_text, merge
from app.processing.notices.metadata_extractor import applies_to, read_notice, title_from_filename
from app.processing.notices.revision_detector import Version, compare, differs, same_subject
from app.schemas.notice import ExtractedFacts

REGISTRATION = """12th October 2026
CIRCULAR \u2013 Course Registration for Even Semester AY 2026-2027
Programs: B.Tech 2023 | Online Registration Start Date: 15th October 2026, 1.00 PM | Online Registration End Date: 22nd October 2026, 5.00 PM
Programs: B.Tech 2024 | Online Registration Start Date: 16th October 2026, 1.00 PM | Online Registration End Date: 23rd October 2026, 5.00 PM
Programs: M.Tech 2025, MSW 2025 & BSW (Hons.) 2024 | Online Registration Start Date: 29th October 2026 | Online Registration End Date: 4th November 2026 5.00 PM
Programs: Re-Registration - All Batches | Online Registration Start Date: 2nd November 1.00 PM | Online Registration End Date: 19th November 5.00 PM"""
FEES = """Coimbatore - 641 112 Tamil Nadu, India Ph: +91 422 2685000
AMRITA/CBE/ODA/09/2026/06
18" September, 2026
CIRCULAR
Sub: Tuition Fee Payment and Course Registration\u2014 Even Semester AY 2026\u20142027-
Coimbatore Campus \u2014 Reg.
S.No: 2 | Name of the Programme and Semester: 2025 admissions (Fourth Semester) M Tech and MSW | Last Date for Fee Payment: 27.10.2026
Dr. Sasangan Ramanathan
Dean Academics"""
CHANGE = """16th November 2026
Circular \u2013 Elective Change (Sem 6)\u2013 Even Semester AY 2026 -2027
Students who wish to change a registered elective may use the below MS Form link to exercise the option.
The link will be available from 16th November 2026, 5 PM to 18th November 2026, 5 PM."""


def test_a_schedule_gives_one_deadline_for_each_group():
    facts = read_notice([REGISTRATION], [REGISTRATION])
    assert facts["title"] == "Course Registration for Even Semester AY 2026-2027"
    assert facts["issue_date"] == date(2026, 10, 12)
    found = {
        action["action_description"].split(": ")[1]: (action["deadline"], action["deadline_time"])
        for action in facts["actions"]
    }
    assert found["B.Tech 2024"] == (date(2026, 10, 23), time(17))
    # The year is not printed there; it follows from the date of the notice.
    assert found["Re-Registration - All Batches"] == (date(2026, 11, 19), time(17))
    assert facts["audience_scope"]["batch_years"] == []


def test_a_letterhead_and_signature():
    facts = read_notice([FEES], [FEES])
    assert facts["title"] == "Tuition Fee Payment and Course Registration \u2014 Even Semester AY 2026-2027"
    assert (facts["reference_number"], facts["issuing_authority"]) == ("AMRITA/CBE/ODA/09/2026/06", "Dean Academics")
    assert facts["issue_date"] == date(2026, 9, 18)
    assert facts["actions"][0]["deadline"] == date(2026, 10, 27)


def test_a_semester_in_the_title_names_its_batch():
    facts = read_notice([CHANGE], [CHANGE])
    assert facts["audience_scope"]["batch_years"] == [2024]
    assert (facts["expiry_date"], facts["actions"][0]["deadline_time"]) == (date(2026, 11, 18), time(17))


@pytest.mark.parametrize(
    ("line", "degree", "batch", "expected"),
    [
        ("Programs: B.Tech 2024 | End Date: 23.10.2026", "BTECH", 2024, True),
        ("Programs: B.Tech 2024 | End Date: 23.10.2026", "BTECH", 2023, False),
        ("Programs: M.Tech 2024 | End Date: 23.10.2026", "BTECH", 2024, False),
        ("S.No: 2 | Name: 2025 admissions (Fourth Semester) M Tech and MSW | Last Date: 1.1.2026", "MTECH", 2025, True),
        (
            "S.No: 2 | Name: 2025 admissions (Fourth Semester) M Tech and MSW | Last Date: 1.1.2026",
            "MTECH",
            2026,
            False,
        ),
        ("Programs: 2026 batches of M.Tech, M.Sc., Int. M.Sc. | End Date: 1.1.2027", "IMSC", 2026, True),
        ("Programs: BA (Hons.) & MA Communication All batches | End Date: 1.1.2027", "BA", 2024, True),
        ("Programs: Re-Registration - All Batches | End Date: 1.1.2027", "BTECH", 2024, None),
    ],
)
def test_whose_line_it_is(line, degree, batch, expected):
    assert applies_to(line, degree, batch) is expected


@pytest.mark.parametrize(
    ("new", "old"),
    [
        ("End Semester Exam Registration Extended", "End Semester Exam Registration"),
        (
            "Revised: Course Registration for Even Semester AY 2026-2027",
            "Course Registration for Even Semester AY 2026-2027",
        ),
        (
            "Extension of last date - Supplementary Examination Registration (Odd Semester AY 2026-2027)",
            "Supplementary Examination Registration (Odd Semester AY 2026-2027)",
        ),
        (
            "Elective Change (Sem 6) - Even Semester AY 2026-2027 - Extended",
            "Elective Change (Sem 6)\u2013 Even Semester AY 2026 -2027",
        ),
        ("Independence Day Celebration - Change of Venue", "Independence Day Celebration"),
        ("Tuition Fee Payment - Revised Schedule", "Tuition Fee Payment"),
    ],
)
def test_versions_of_one_notice(new, old):
    assert same_subject(new, old, 0.45)


@pytest.mark.parametrize(
    ("new", "old"),
    [
        (
            "Elective Change (Sem 4)\u2013 Even Semester AY 2026 -2027",
            "Elective Change (Sem 6)\u2013 Even Semester AY 2026 -2027",
        ),
        ("Course Registration for Even Semester AY 2026-2027", "Course Registration for Odd Semester AY 2026-2027"),
        (
            "Supplementary Examination Registration (Odd Semester AY 2026-2027)",
            "Supplementary Examination Registration (Even Semester AY 2025-2026)",
        ),
        (
            "Course Registration for Even Semester AY 2026-2027",
            "Tuition Fee Payment and Course Registration \u2014 Even Semester AY 2026-2027",
        ),
        (
            "Working Days \u2014 25th and 28th September 2026",
            "Instructional Working Day on Sunday, 02 August 2026 \u2014 Drug-Free India Campaign",
        ),
        ("Midterm Examination Schedule", "End Semester Examination Schedule"),
    ],
)
def test_similar_titles_that_are_different_notices(new, old):
    assert not same_subject(new, old, 0.95)


def _version(**changes):
    action = {
        "action_description": "Submit the exam registration form",
        "deadline": date(2027, 1, 6),
        "deadline_time": None,
    }
    values = {
        "title": "Exam Registration",
        "text": "Submit the form.",
        "venue": "Main Hall",
        "actions": [action],
        **changes,
    }
    return Version(**values)


def test_what_changed_between_versions():
    later = {
        "action_description": "Submit the exam registration form",
        "deadline": date(2027, 1, 13),
        "deadline_time": time(17),
    }
    diff = compare(_version(), _version(venue="Anugraha Hall", actions=[later]))
    assert diff["changed_dates"] == [
        {"what": "Submit the exam registration form", "old": "6 January 2027", "new": "13 January 2027, 17:00"}
    ]
    assert diff["changed_venue"] == {"old": "Main Hall", "new": "Anugraha Hall"}
    assert not differs(compare(_version(), _version()))


def test_a_model_can_add_only_what_the_notice_prints():
    facts = read_notice([CHANGE], [CHANGE])
    read = ExtractedFacts.model_validate(
        {
            "issuing_authority": "Registrar",
            "venue": "Main Hall",
            "effective_date": "2026-11-16",
            "expiry_date": "2026-12-31",
            "plain_summary": "Change an elective by 20 November 2026.",
            "actions": [
                {"description": "Pay the fee", "deadline": "2026-11-25", "quote": "Pay the fee by 25 November"},
                {
                    "description": "Form opens",
                    "deadline": "2026-11-16",
                    "quote": "available from 16th November 2026, 5 PM",
                },
            ],
        }
    )
    merged = merge(facts, read, CHANGE)
    assert (merged["issuing_authority"], merged["venue"], merged["plain_summary"]) == (None, None, None)
    assert merged["effective_date"] is None  # The same day as the notice itself.
    assert merged["expiry_date"] == date(2026, 11, 18)
    assert [action["deadline"] for action in merged["actions"]] == [date(2026, 11, 18), date(2026, 11, 16)]


def test_a_summary_with_another_number_is_dropped():
    assert grounded_text("Pay Rs. 700 by 5 September 2026.", "Fee 700, last date 05.09.2026") is not None
    assert grounded_text("Pay Rs. 900 by 5 September 2026.", "Fee 700, last date 05.09.2026") is None


@pytest.mark.parametrize(
    "written", ["25 September and 28 September 2026", "25th and 28th September 2026", "25 to 28 September 2026"]
)
def test_days_that_share_a_month(written):
    assert (
        grounded_text(f"Regular working days: {written}.", "25th and 28th September 2026 will be working days")
        is not None
    )
    assert (
        grounded_text("Working days: 24 and 28 September 2026.", "24 buses run on 25th and 28th September 2026") is None
    )


def test_an_unreadable_poster_is_named_after_its_file():
    assert read_notice(["-80th Independence\nnan aan Gl | NY"], ["a | be"])["title"] is None
    assert title_from_filename("80th-Independence-Day.pdf") == "80th Independence Day"


@pytest.mark.parametrize("order", [1, -1])
def test_each_batch_keeps_its_own_earlier_date(order):
    def lines(first):
        return [
            {
                "action_description": f"B.Tech {year}: submit the form on or before {first + n} January 2027, 5.00 PM.",
                "deadline": date(2027, 1, first + n),
                "deadline_time": time(17),
            }
            for n, year in ((0, 2024), (2, 2023))
        ]

    diff = compare(_version(actions=lines(4)), _version(actions=lines(11)[::order]))
    assert {item["what"][:11]: (item["old"], item["new"]) for item in diff["changed_dates"]} == {
        "B.Tech 2024": ("4 January 2027, 17:00", "11 January 2027, 17:00"),
        "B.Tech 2023": ("6 January 2027, 17:00", "13 January 2027, 17:00"),
    }
    assert diff["changed_other"] == []


def test_a_batch_that_was_dropped_is_said_so():
    def one(year):
        return [
            {
                "action_description": f"Registration ends: B.Tech {year}",
                "deadline": date(2027, 1, 4),
                "deadline_time": None,
            }
        ]

    diff = compare(_version(actions=one(2024)), _version(actions=one(2025)))
    assert [item["what"] for item in diff["changed_other"]] == ["Added", "Removed"] and not diff["changed_dates"]


def test_an_action_does_not_repeat_its_deadline():
    page = "Sub: Exam Form\nB.Tech 2024: submit the form on or before 4 January 2027, 5.00 PM."
    action = read_notice([page], [page])["actions"][0]
    assert (action["action_description"], action["deadline"]) == ("B.Tech 2024: submit the form", date(2027, 1, 4))
