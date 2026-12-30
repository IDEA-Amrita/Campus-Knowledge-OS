"""The rows of a curriculum's tables, read cell by cell. All courses here are made up."""

import pytest

from app.processing.curriculum.parser import parse_curriculum
from app.processing.curriculum.tables import clean_name, read_rows
from app.processing.pipeline import _semesters

HEADS = ["Course Code", "Course Title", "L T P", "Cr"]


def page(*lines: str) -> str:
    return "\n".join(lines)


@pytest.mark.parametrize(
    ("printed", "meant"),
    [
        ("Machine Learning *", "Machine Learning"),
        ("Yoga Practice\u2217", "Yoga Practice"),
        ("Design of Al- gorithms", "Design of Algorithms"),
        ("Flexible- Stretchable Circuits", "Flexible-Stretchable Circuits"),
        ("Real- time Systems", "Real-time Systems"),
        ("(AEC) English I", "English I"),
        ("Elective Bundle 3 Print Science Writing", "Science Writing"),
        ("Core Module Media Ethics", "Media Ethics"),
        ("Free Electives (Astronomy for All)", "Astronomy for All"),
        ("1. Rocket Science", "Rocket Science"),
        ("Water Resources 0", "Water Resources"),
        ("Soil Mechanics P/F Open Elective A", "Soil Mechanics"),
        ("Analysis of Tall Buildings Analysis of Tall Buildings", "Analysis of Tall Buildings"),
        ("LIVE -IN- LAB II", "Live-in-Labs II"),
        ("Cloud Computing &Security", "Cloud Computing & Security"),
        ("h i l b Rocket Internship", "Rocket Internship"),
        ("i Hybrid Rockets", "Hybrid Rockets"),
        ("e Commerce", "e Commerce"),
        ("C Programming", "C Programming"),
    ],
)
def test_names_lose_what_ran_into_them(printed, meant):
    assert clean_name(printed) == meant


def loads(found):
    return {code: tuple(row[key] for key in "ltpc") for code, row in found.courses.items()}


def test_numbers_belong_to_their_columns():
    found = read_rows(
        [
            ["Sl", "Course Code", "Type", "Course Title", "L T P", "Credits", "Exam pattern"],
            ["1", "21ABC101", "Core", "Rocket Science", "3 0 2", "4", "70:30"],
            ["2", "21ABC102", "Core", "Planet Studies 2", "2 1 0", "3", "70:30"],
            ["3", "21ABC103", "Core", "Mission Control", "0 0 3", "P/F", "70:30"],
        ]
    )
    assert loads(found) == {
        "21ABC101": ("3", "0", "2", "4"),
        "21ABC102": ("2", "1", "0", "3"),
        "21ABC103": ("0", "0", "3", "P/F"),
    }
    assert found.courses["21ABC102"]["name"] == "Planet Studies 2"


def test_credits_can_stand_before_the_hours():
    found = read_rows([["Code", "Title", "Credits", "L T P"], ["21ABC101", "Rocket Science", "4", "3-0-2"]])
    assert loads(found) == {"21ABC101": ("3", "0", "2", "4")}


def test_a_category_in_the_cell_of_the_code():
    found = read_rows(
        [
            HEADS,
            ["21ABC101 IDC", "Rocket Science", "3 0 0", "3"],
            ["21ABC102 (VAC)", "Planet Studies", "2 0 0", "2"],
            ["21ABC103 CORE COURSE", "Mission Control", "3 1 0", "4"],
        ]
    )
    assert list(found.courses) == ["21ABC101", "21ABC102", "21ABC103"]


@pytest.mark.parametrize(
    "heading",
    [
        ["SEMESTER 1", "", "", "", "SEMESTER 2", "", "", ""],
        ["", "SEMESTER 1", "", "", "", "SEMESTER 2", "", ""],
        ["SEMESTER 1 SEMESTER 2", "", "", "", "", "", "", ""],
    ],
)
def test_two_semesters_side_by_side(heading):
    found = read_rows(
        [
            [*HEADS, *HEADS],
            heading,
            ["21ABC101", "Rocket Science", "3 0 0", "3", "21ABC111", "Orbits", "3 1 0", "4"],
            ["", "Open Elective A", "3 0 0", "3", "21ABC112", "Planet Studies", "2 0 0", "2"],
            ["", "Total", "", "16", "21ABC113", "Mission Control", "0 0 2", "1"],
            ["", "", "", "", "", "Total", "", "17"],
            ["21ABC201", "Total Quality of Comets", "3 0 0", "3", "21ABC202", "Moons", "3 0 0", "3"],
        ]
    )
    assert found.semesters == {"21ABC101": 1, "21ABC111": 2, "21ABC112": 2, "21ABC113": 2}
    assert found.totals == {1: 16, 2: 17}
    assert [(semester, name) for semester, name, _ in found.uncoded] == [(1, "Open Elective A")]


def test_two_semesters_go_on_over_the_page():
    first = read_rows(
        [
            [*HEADS, *HEADS],
            ["SEMESTER 3", "", "", "", "SEMESTER 4", "", "", ""],
            ["21ABC101", "Rocket Science", "3 0 0", "3", "21ABC111", "Orbits", "3 1 0", "4"],
        ]
    )
    second = read_rows([["21ABC102", "Comets", "3 0 0", "3", "21ABC112", "Moons", "3 0 0", "3"]], first)
    assert second.semesters == {"21ABC102": 3, "21ABC112": 4}


def test_a_choice_and_a_course_made_of_two():
    found = read_rows(
        [
            HEADS,
            ["21PHY101/ 21CHY101", "Physics of Rockets / Chemistry of Fuels", "3 0 0", "3"],
            ["21ABC104", "Foundations of Space* 21ABC105 -Stars 21ABC106 -Galaxies", "3 0 2", "4"],
        ]
    )
    ((choice, _),) = found.choices
    assert choice.codes == ["21PHY101", "21CHY101"]
    assert choice.names == ["Physics of Rockets", "Chemistry of Fuels"]
    assert found.courses["21ABC104"]["name"] == "Foundations of Space"
    assert found.parts == {"21ABC105": ("Stars", "21ABC104"), "21ABC106": ("Galaxies", "21ABC104")}


def test_a_row_that_names_its_own_semester_is_an_option():
    found = read_rows(
        [
            ["Semester", "Course Code", "Course Title", "L T P", "Cr"],
            ["1", "21TAM101", "Tamil I", "2 0 0", "2"],
            ["2", "21TAM102", "Tamil II", "2 0 0", "2"],
        ]
    )
    assert found.semesters == {}
    assert found.options == {"21TAM101": 1, "21TAM102": 2}


def parsed(text: str, table: list[list[str]]):
    return parse_curriculum([text], [table])


def test_a_choice_is_one_row_of_its_semester():
    result = parsed(
        page(
            "SEMESTER I",
            "Course Code Course Title L T P Cr",
            "21ABC101 Rocket Science 3 0 2 4",
            "21PHY101/ Physics of Rockets /",
            "3 0 0 3",
            "21CHY101 Chemistry of Fuels",
            "Free Elective I 3 0 0 3",
            "TOTAL 10",
        ),
        [
            HEADS,
            ["21ABC101", "Rocket Science", "3 0 2", "4"],
            ["21PHY101/ 21CHY101", "Physics of Rockets / Chemistry of Fuels", "3 0 0", "3"],
            ["", "Free Elective I", "3 0 0", "3"],
            ["TOTAL", "", "", "10"],
        ],
    )
    semester = _semesters(result)[1]
    assert semester["total"] == 10
    assert [(row["name"], row.get("codes")) for row in semester["others"]] == [
        ("Physics of Rockets / Chemistry of Fuels", ["21PHY101", "21CHY101"]),
        ("Free Elective I", None),
    ]
    assert result.courses["21CHY101"]["course_name"] == "Chemistry of Fuels"
    assert result.courses["21CHY101"]["semester"] == 1


@pytest.mark.parametrize(
    ("printed", "total", "kept"),
    [("7", 7, None), ("4", 4, None), ("4+[3]", 4, None), ("4/7", 4, None), ("9", None, "9")],
)
def test_a_total_is_stated_only_when_the_rows_add_up(printed, total, kept):
    rows = [
        HEADS,
        ["21ABC101", "Rocket Science", "3 0 2", "4"],
        ["21LIV390", "Live-in-Labs", "", "3"],
        ["Total", "", "", printed],
    ]
    text = page("SEMESTER V", "Course Code Course Title L T P Cr", "21ABC101 Rocket Science 3 0 2 4")
    result = parsed(page(text, "21LIV390 Live-in-Labs 3", f"Total {printed}"), rows)
    semester = _semesters(result)[5]
    assert (semester["total"], semester["printed"]) == (total, kept)


def test_a_name_cut_at_the_end_of_a_line_is_completed_from_its_syllabus():
    listed = page("SEMESTER I", "Course Code Course Title L T P Cr", "21ABC101 Rocket Safety and 3 0 0 3", "TOTAL 3")
    result = parse_curriculum([listed, page("21ABC101 ROCKET SAFETY AND 3 0 0 3", "HANDLING OF FUELS")])
    assert result.courses["21ABC101"]["course_name"] == "Rocket Safety and Handling of Fuels"


def test_a_list_ends_where_the_electives_begin():
    result = parse_curriculum(
        [
            page(
                "SEMESTER 7 (Common for all)",
                "Course Code Course Title L T P Cr",
                "21ABC101 Rocket Science 3 0 0 3",
                "TOTAL 3",
                "ORBIT STREAM FUEL STREAM",
                "21ABC431 Comets 3 0 0 3",
                "LANGUAGES",
                "21TAM101 Tamil I 2 0 0 2",
            )
        ]
    )
    assert {code: (one["semester"], one["elective_group_id"]) for code, one in result.courses.items()} == {
        "21ABC101": (7, None),
        "21ABC431": (None, "Professional Electives"),
        "21TAM101": (None, "Languages"),
    }


@pytest.mark.parametrize(
    ("printed", "code"),
    [("24 ENG101", "24ENG101"), ("2OCYS495", "20CYS495"), ("23IoT231M", "23IOT231M"), ("232AEE497", "23AEE497")],
)
def test_codes_with_slips_of_the_pen(printed, code):
    result = parse_curriculum(
        [page("SEMESTER I", "Course Code Course Title L T P Cr", f"{printed} Rocket Science 3 0 0 3")]
    )
    assert list(result.courses) == [code]


def test_a_stray_letter_is_left_out_when_another_place_prints_the_name_without_it():
    rows = ["21ABC101 S Rocket Science II 3 1 0 4", "21ABC102 C Programming 3 0 0 3"]
    names = ["21ABC101 Rocket Science II 3 1 0 4", "21ABC102 Programming 3 0 0 3"]
    found = parse_curriculum([page("Semester 1", *rows), page("Syllabus", *names)])
    said = {code: course["course_name"] for code, course in found.courses.items()}
    assert said == {"21ABC101": "Rocket Science II", "21ABC102": "C Programming"}


@pytest.mark.parametrize("heading", ["MODERN INDIAN LANGUAGES (MIL)", "Languages", "Useful for everybody"])
def test_languages_and_amrita_values_are_no_professional_electives(heading):
    found = parse_curriculum(
        [
            page(
                "PROFESSIONAL ELECTIVES",
                "21ABC331 Moon Rovers 3 0 0 3",
                heading,
                "21TAM101 Tamil I 2 0 0 2",
                "21AVP210 Mural Art 1 0 0 1",
            )
        ]
    )
    groups = {code: (course["elective_group_id"], course["course_type"]) for code, course in found.courses.items()}
    assert groups == {
        "21ABC331": ("Professional Electives", "PE"),
        "21TAM101": ("Languages", None),
        "21AVP210": (None, None),
    }
