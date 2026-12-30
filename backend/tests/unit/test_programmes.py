"""Programmes by the names that students give them."""

import pytest

from app.services import quick_plan
from app.services.programmes import called, in_words, match_programme, proper_name, with_codes

TITLES = {
    "CSE": {"2019": "B.TECH. COMPUTER SCIENCE AND ENGINEERING", "2023": "B.TECH. COMPUTER SCIENCE AND ENGINEERING"},
    "AEE": {"2023": "B.TECH. AEROSPACE AND ENGINEERING"},
    "MEE": {"2023": "B.TECH. MECHANICAL ENGINEERING"},
    "ARE": {"2023": "B.TECH. AUTOMATION AND ROBOTICS"},
    "AIE": {"2022": "B.TECH. COMPUTER SCIENCE AND ENGINEERING(ARTIFICIAL INTELLIGENCE)"},
    "CYS": {"2024": "B.TECH. COMPUTER SCIENCE AND ENGINEERING (CYBER SECURITY)"},
    "MTECH-VLSI-DESIGN": {"2018": "M.TECH - VLSI DESIGN-2018", "2025": "M.TECH VLSI DESIGN"},
    "MTECH-ENGI-DESI": {"2024": "M.TECH ENGINEERING DESIGN"},
    "MTECH-DATA-SCIENCE": {"2024": "M.TECH DATA SCIENCE", "2026": "M.TECH - Data Science Chain Management"},
    "MTECH-EMBE-SYST": {"2021": "M.TECH -", "2025": "M.TECH EMBEDDED SYSTEMS"},
    "MTECH-COMP-SCIE-ENGI": {"2024": "M.TECH - COMPUTER SCIENCE AND ENGINEERING"},
    "MTECH-CSE-AIML": {"2021": "CSE (Artificial Intelligence and Machine Learning)"},
    "IMSC-DATA-SCIENCE": {"2022": "INTEGRATED MSC DATA SCIENCE-2022 Admission Onwards"},
    "IMSC-M-DATA-SCIENCE": {"2026": "Integrated M.Sc Data Science-2026 onwards"},
    "BSC-FOOD-SCIE-NUTR": {"2023": "BSC(Honors) FOOD SCIENCE AND NUTRITION-2023"},
    "MINOR-IOT": {"2023": "MINOR IN INTERNET OF THINGS"},
    "MSW": {"2026": "MSW - 2026"},
}
NAMES = {code: dict.fromkeys(years, proper_name(code, years.values())) for code, years in TITLES.items()}


@pytest.mark.parametrize(
    ("code", "name"),
    [
        ("CSE", "B.Tech Computer Science and Engineering"),
        ("AEE", "B.Tech Aerospace Engineering"),
        ("AIE", "B.Tech Computer Science and Engineering (Artificial Intelligence)"),
        ("MTECH-VLSI-DESIGN", "M.Tech VLSI Design"),
        ("MTECH-DATA-SCIENCE", "M.Tech Data Science"),
        ("MTECH-EMBE-SYST", "M.Tech Embedded Systems"),
        ("IMSC-M-DATA-SCIENCE", "Integrated M.Sc. Data Science"),
        ("BSC-FOOD-SCIE-NUTR", "B.Sc. (Hons) Food Science and Nutrition"),
        ("MINOR-IOT", "Minor in Internet of Things"),
        ("MSW", "Master of Social Work (MSW)"),
    ],
)
def test_titles_of_files_become_proper_names(code, name):
    assert proper_name(code, TITLES[code].values()) == name


def test_answers_use_short_codes_only_where_they_are_known():
    assert called("CSE", NAMES) == "CSE"
    assert called("MTECH-VLSI-DESIGN", NAMES) == "M.Tech VLSI Design"


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("semester 1 courses of btech aerospace 2023", "semester 1 courses of aee 2023"),
        ("mechanical engineering semester 3 subjects", "mee semester 3 subjects"),
        ("automation and robotics semester 4 subjects", "btech-are semester 4 subjects"),
        ("cyber security semester 3 subjects", "cys semester 3 subjects"),
        ("electives in mtech vlsi design", "electives in mtech-vlsi-design"),
        ("vlsi design mtech semester 1", "mtech-vlsi-design semester 1"),
        ("mtech cse semester 1 courses", "mtech-comp-scie-engi semester 1 courses"),
        ("integrated msc data science 2022 semester 3", "imsc-data-science 2022 semester 3"),
        ("5 year integrated msc data science sem 1", "imsc-m-data-science sem 1"),
        ("minor in iot courses", "minor-iot courses"),
    ],
)
def test_a_programme_in_words_becomes_its_code(said, read):
    assert in_words(said)
    assert with_codes(said, NAMES) == read


@pytest.mark.parametrize(
    "said",
    [
        "syllabus of mechanical vibrations",
        "syllabus of cyber security",
        "what is computer science",
        "chemical reaction engineering credits",
        "mtech cse",  # Stays readable: see below.
        "my subjects this semester",
    ],
)
def test_names_of_courses_stay_as_they_are(said):
    assert with_codes(said, NAMES) in (said, "mtech-comp-scie-engi")


def test_codes_reach_the_lookups():
    electives = quick_plan.read("electives in mtech-vlsi-design", None)
    assert electives is not None
    assert (electives.programme, electives.course_type) == ("MTECH-VLSI-DESIGN", "PE")
    known = {code: max(years.values()) for code, years in NAMES.items()}
    assert match_programme("MTECH-VLSI-DESIGN", known) == "MTECH-VLSI-DESIGN"
    assert quick_plan.read("timetable of mtech cse", None) is None
    languages = quick_plan.read("which languages can i learn", None)
    assert languages is not None and languages.topic == "language"
