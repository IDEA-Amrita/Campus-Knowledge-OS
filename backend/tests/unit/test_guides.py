"""The guides to certificates, exams, accounts, hostels and rules, with made-up pages."""

import re
import uuid

import pytest

from app.models import Document
from app.services import guide_service
from app.services.guide_service import GUIDES, _Pages, _tidy, _understands, written
from app.services.guides import PAGES

TEXTS = {
    "steps": (
        "Revaluation is applicable only for the theory courses. Complete the application form and pay the fee, Payment"
        " option: Online (SBI Collect). Revaluation form along with the payment receipt to be submitted within 7 days"
        " from the date of publication of results in person/mail to exams@campus.test. The amount paid by the student"
        " will be refunded if there is a grade change after revaluation. 11.Transcript Application form for Transcript"
        " can be downloaded from our intranet page. Complete the form, and make the necessary payment through SBI"
        " collect. The student will receive a reply from transcript@campus.test once the transcript is ready. Mobile"
        " phone, tablet, smart watch, programmable calculators or any other electronic communication gadgets are"
        " strictly prohibited inside the exam hall. Students are not permitted to leave the exam hall before half of the"
        " exam duration. (example: for a 3-hour exam, you will not be permitted to leave the hall before 1.5 hours)."
        " Admit Card, ID Card, Uniform (UG-mandatory, PG - formal dress code). Apply for the missed midterm exams within"
        " five working days from the date of last exam. Allowed only for the students missed their midterm on genuine"
        " medical reasons only"
    ),
    "forms": "Application Forms Revaluation Missed Midterm Duplicate Certificate",
    "fees": (
        "Transcript For First Copy + Rs.200+18% GST (Rs. 236/-) For each Additional Copy Rs.100+18% GST (Rs. 118/-)"
        " Duplicate Degree Certificate Rs.2500+18% GST (Rs. 2950/-) Duplicate / Name Change - per Grade Sheet"
        " Rs.500+18% GST (Rs. 590/-)"
    ),
    "contacts": "Dy. Controller's Office : +91-422-1112223 Professor",
    "affairs": (
        "All UG students should be in Uniform on all working days (less Saturdays). Our campus is a purely vegetarian"
        " campus. For confidential help and exigencies, students may directly contact the help line: No.91-1234567890"
        " or email to wecare@campus.test"
    ),
    "password": (
        "1.Goto https://cms.cb.amrita.edu 2. Click on 'I forgot my password' 4.Provide your username (Your Username is"
        " your full Roll Number) You will receive an OTP on your registered mobile number to reset your password."
        " please send an email to cmshelp@campus.test"
    ),
    "hostel rules": (
        "Cooking in hostel rooms is strictly prohibited. Confiscated appliances will not be returned. All must remain in"
        " their rooms by 9:00 P.M. (8:30 P.M. for girls). Slno.: 1 | Hostel: North House | Contact number: 0422-111-2221"
        " Slno.: 2 | Hostel: South House | Contact number: 0422-111-2222"
    ),
    "hostel": (
        "22,000 sq.m of sports field Basketball courts: 2 Ball Badminton: 4 Cricket: 1 Football: 1 Kabaddi: 2 Tennis: 3"
        " Volley Ball: 5 Athletic track Olympic standard swimming pool Sports Facilities: Gymnasium"
    ),
}


def pages() -> _Pages:
    held = {
        key: (Document(id=uuid.uuid4(), title=PAGES[key], filename="page", doc_type="campus"), [(1, text)])
        for key, text in TEXTS.items()
    }
    return _Pages(held)


def guide_for(message: str) -> str | None:
    text = _tidy(message)
    return next((one.name for one in GUIDES if _understands(one, text)), None)


def answer(message: str) -> str:
    text = _tidy(message)
    guide = next(one for one in GUIDES if _understands(one, text))
    return written(guide, text, pages()) or ""


@pytest.mark.parametrize(
    ("message", "guide"),
    [
        ("how to apply for revaluation", "revaluation"),
        ("i forgot my admit card at home", "lost admit card"),
        ("i lost my hall ticket for the end sem exam", "lost admit card"),
        ("i lost my id card and i have exam tomorrow", "exam without id card"),
        ("how to get a new id card", "new id card"),
        ("i missed my midterm due to fever what should i do", "missed midterm"),
        ("what should i bring for the exam", "what to bring to an exam"),
        ("can i use a programmable calculator in the exam", "rules in the exam hall"),
        ("where can i see the seating plan", "seating plan"),
        ("i broke my hand can i write the exam", "scribe"),
        ("i lost my degree certificate", "duplicate certificates"),
        ("how much does a transcript cost", "transcript"),
        ("how to get my certificates attested", "attestation"),
        ("no backlog certificate", "rank, no backlog and grade explanation"),
        ("cgpa conversion certificate", "cgpa conversion certificate"),
        ("name change in degree certificate", "name change"),
        ("how to pay the exam fee through sbi collect", "sbi collect"),
        ("fee paid but status pending", "fee payment not shown"),
        ("bonafide certificate for passport", "bonafide certificate"),
        ("how to get tc", "transfer certificate and no dues"),
        ("wes transcript", "certificates for universities abroad"),
        ("my wifi is not working", "wi-fi trouble"),
        ("how to connect wifi on android", "wi-fi on android"),
        ("i bought a new laptop how to get wifi", "wi-fi on windows"),
        ("i forgot my cms password", "cms password"),
        ("my mailbox is full", "mail and drive storage"),
        ("will my college mail work after i graduate", "account after leaving"),
        ("how to post a circular on intranet", "other support"),
        ("how to apply hostel leave", "home pass"),
        ("how to vacate the hostel", "leaving the hostel"),
        ("how can a day scholar join the hostel", "joining the hostel"),
        ("can i keep an induction stove in my room", "hostel rules"),
        ("grievance contact", "complaints"),
        ("where to complain about a senior ragging me", "ragging"),
        ("i feel very stressed about exams", "someone to talk to"),
        ("do pg students need uniform", "uniform for pg"),
        ("can i wear jeans to college", "dress code"),
        ("my parents are coming tomorrow can they come to hostel", "visits of parents"),
        ("can i bring my bike to campus", "vehicles on campus"),
        ("is there a tennis court", "sports facilities"),
        ("how to book transit room", "transit room"),
        ("how to register for swayam nptel", "nptel enrolment"),
    ],
)
def test_the_guide_for_an_everyday_question(message, guide):
    assert guide_for(message) == guide


@pytest.mark.parametrize(
    "message",
    [
        "teach me transcripts in biology",  # A word that no guide knows.
        "when is the mid sem exam",
        "syllabus of national service scheme",
        "how many credits is nss",
        "missed midterm schedule",
        "who is the warden of agasthya",
        "stress analysis of beams questions",
        "is there a bus to town",
        "when is the library open",
        "can i take nptel courses for credits",
        "teach me matlab",
        "how to play tennis",
    ],
)
def test_other_questions_are_left_to_others(message):
    assert guide_for(message) is None


def test_only_what_was_asked_for():
    assert answer("transcript fee").startswith("The first copy costs **\u20b9236** and each further copy **\u20b9118**")
    assert "SBI Collect" not in answer("transcript fee")
    whole = answer("how to get a transcript")
    assert "SBI Collect" in whole and "\u20b9236" in whole
    assert answer("last date for revaluation") == (
        "Hand in the form with the payment receipt **within 7 days of the results**, at the exam office or by mail to"
        " exams@campus.test. [1]"
    )
    assert answer("is there a tennis court") == "**Yes.** The campus has **3 tennis courts**. [1]"
    assert answer("how many tennis courts are there") == "The campus has **3 tennis courts**. [1]"


def test_one_of_several_certificates():
    said = answer("duplicate degree certificate fee")
    assert "2950" in said and "590" not in said
    said = answer("how much is a duplicate grade sheet")
    assert "590" in said and "2950" not in said


@pytest.mark.parametrize(
    ("message", "opening"),
    [
        ("can i cook in my room", "**No.** "),
        ("is cooking prohibited in hostel", "Cooking"),
        ("is non veg available in campus", "**No.** "),
        ("is uniform compulsory", "**Yes.** "),
        ("can i come to college without uniform", "**No.** "),
        ("do i have to wear uniform on saturday", "**No.** "),
        ("can i wear uniform on saturday", "UG students wear"),
        # Only the programmable ones are forbidden.
        ("can i use a programmable calculator in the exam", "**No.** "),
        ("can i use a calculator in the exam", "**Programmable** calculators"),
    ],
)
def test_yes_and_no(message, opening):
    assert answer(message).startswith(opening)


def test_steps_are_numbered_and_the_contact_is_no_step():
    said = answer("i forgot my cms password")
    assert "1. Open cms.cb.amrita.edu" in said and "3. Enter the code" in said
    assert said.endswith("Still stuck? Write to cmshelp@campus.test. [1]") and "4." not in said


def test_every_hostel_gets_a_row():
    said = answer("hostel phone numbers")
    assert "| North House | 0422-111-2221 [1] |" in said and "| South House | 0422-111-2222 [1] |" in said


def test_a_page_that_changed_says_nothing():
    guide = next(one for one in GUIDES if one.name == "vegetarian campus")
    changed = _Pages({"affairs": (pages().held["affairs"][0], [(1, "The canteens were renovated.")])})
    assert written(guide, "is non veg available", changed) is None
    assert written(guide, "is non veg available", _Pages({})) is None


def test_the_source_holds_what_was_quoted():
    shown = pages()
    guide = next(one for one in GUIDES if one.name == "revaluation")
    said = written(guide, "how to apply for revaluation", shown) or ""
    sources = shown.evidence()
    assert {int(number) for number in re.findall(r"\[(\d+)\]", said)} == set(range(1, len(sources) + 1))
    assert "within 7 days" in sources[0].content and "1112223" in sources[-1].content


def test_somebody_in_danger_reads_the_numbers_first():
    said = {}
    for message in ("i want to end my life", "bro i failed everything and i dont want to live anymore"):
        guide = guide_service.urgent(message)
        assert guide, message
        said[message] = written(guide, message, pages()) or ""
        assert said[message].index("112") < said[message].index("91-1234567890")
    assert not any(map(guide_service.urgent, ("kill the process with signal 9", "deadline is killing me", "end sem")))
    assert "112" not in answer("who can i talk to about anxiety")


def test_the_rules_are_well_formed():
    names = [guide.name for guide in GUIDES]
    assert len(names) == len(set(names))
    for guide in GUIDES:
        for line in guide.lines:
            assert line.page in PAGES, guide.name
            assert line.verdict in ("", "Yes", "No") and line.must in ("", "Yes", "No")
            groups = re.compile(line.printed).groups
            used = [int(number) for number in re.findall(r"\{(\d)\}", line.says)]
            assert all(number < groups for number in used), (guide.name, line.says)
    assert guide_service.LONGEST > 10
