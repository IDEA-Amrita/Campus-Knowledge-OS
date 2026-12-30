"""Extraction checks against generated PDFs with known contents."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pymupdf
from app.processing.common.names import person_name
from app.processing.common.pdf_reader import ExtractionError, _course_codes, _whitened, extract_document
from app.processing.curriculum.parser import parse_curriculum
from app.processing.pyq.lines import read_lines
from app.processing.notices.candidates import notice_candidates
from app.processing.common.tables import _is_noise, _scan_grid, page_with_tables, scan_with_table, table_lines
from app.processing.common.text_dates import check_dates, find_dates
from app.processing.campus.timetable import advisors, parse_timetable, parse_week


def table_pdf(path: Path) -> None:
    """Two semesters on one page, one cell per word box, with a wrapped name."""
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        y = 60
        for heading, rows in (
            ("SEMESTER III", [("CSE", "19CSE201", "Advanced Programming", "2 0 3 3"), ("MAT", "19MAT201", "Discrete Mathematics", "3 1 0 4")]),
            ("SEMESTER IV", [("CSE", "19CSE211", "Computer Organization", "3 0 0 3"), ("CSE", "19CSE212", "Broken Row", "3 0 x 3")]),
        ):
            page.insert_text((72, y), heading)
            y += 24
            for category, code, name, hours in rows:
                for x, value in ((72, category), (120, code), (200, name), *zip((400, 425, 450, 475), hours.split())):
                    page.insert_text((x, y), value)
                y += 20
        pdf.save(path)


def schedule_page(pdf: pymupdf.Document) -> pymupdf.Page:
    """An exam grid: one date for two sessions, and an empty cell."""
    page = pdf.new_page(width=600, height=400)
    page.insert_text((40, 30), "Midterm schedule", fontsize=14)
    for x0, y0, x1, y1, value in (
        (40, 50, 160, 90, "Date"), (160, 50, 280, 90, "Session"), (280, 50, 430, 90, "CSE"), (430, 50, 580, 90, "ECE"),
        (40, 90, 160, 170, "05-01-2027"), (160, 90, 280, 130, "Morning"), (280, 90, 430, 130, "23CSE301"), (430, 90, 580, 130, "23ECE301"),
        (160, 130, 280, 170, "Afternoon"), (280, 130, 430, 170, ""), (430, 130, 580, 170, "23ECE302"),
        (40, 170, 160, 210, "06-01-2027"), (160, 170, 280, 210, "Morning"), (280, 170, 430, 210, "23CSE302"), (430, 170, 580, 210, ""),
    ):
        page.draw_rect((x0, y0, x1, y1))
        page.insert_text((x0 + 8, y0 + 26), value, fontsize=14)
    return page


def has_tesseract() -> bool:
    try:
        return bool(pymupdf.get_tessdata())
    except RuntimeError:
        return False


class TableLayoutTests(unittest.TestCase):
    def test_scanned_dates_must_agree_with_their_weekday(self):
        disagree = " (date and weekday disagree in the scan, check the original)"
        for read, expected in (("11.11.2026 FN Wednesday", "11.11.2026 FN Wednesday"), ("41.11.2026 FN Wodnocdav", "11.11.2026 FN Wodnocdav"),
                               ("12.11.2026 FN Wednesday", f"12.11.2026{disagree} FN Wednesday"),
                               ("02/1 1/2026 FN Monday", "02/11/2026 FN Monday"), ("30.09.2026 Amrita Vishwa", "30.09.2026 Amrita Vishwa"), ("06/10/2026 FN Tuesdasy", "06/10/2026 FN Tuesdasy")):
            with self.subTest(read):
                self.assertEqual(check_dates(read), expected)

    def test_course_codes_are_repaired_only_when_unambiguous(self):
        for read, expected in (("23 CSE301", "23CSE301"), ("24S WK306", "24SWK306"), ("240EL290 English", "24OEL290 English"),
                               ("22ADMI101", "22ADM101"), ("23CCEI01 /23ECE102", "23CCE101 /23ECE102"), ("22MAT2724", "22MAT2724"),
                               ("20 MAY 2026 at 10 AM 100", "20 MAY 2026 at 10 AM 100")):
            with self.subTest(read):
                self.assertEqual(_course_codes(read), expected)

    def check(self, content):
        lines = {line for line in content.splitlines()}
        for date_, session, course, absent in (("05-01-2027", "Morning", "23CSE301", "06-01-2027"), ("05-01-2027", "Afternoon", "23ECE302", "23CSE30"),
                                               ("06-01-2027", "Morning", "23CSE302", "23ECE30")):
            with self.subTest(course):
                line = next(line for line in lines if course in line)
                self.assertIn(date_, line)
                self.assertIn(session, line)
                self.assertNotIn(absent, line)

    def test_each_row_keeps_its_date_and_headings(self):
        with pymupdf.open() as pdf:
            content, tables = page_with_tables(schedule_page(pdf))
        self.check(content)
        self.assertEqual(len(tables), 1)

    def test_a_table_without_headings_keeps_dates_with_every_row(self):
        rows = [["05-10-2026 FN", "24CSC202 Operating Systems"], [None, "18PHY602 Condensed Matter"], ["06-10-2026 AN", "22MAT224 Optimization"]]
        self.assertEqual(table_lines(rows), ["05-10-2026 FN | 24CSC202 Operating Systems", "05-10-2026 FN | 18PHY602 Condensed Matter",
                                             "06-10-2026 AN | 22MAT224 Optimization"])

    def test_a_second_table_uses_its_own_headings(self):
        rows = [["Date & Day", "CSE", "ECE"], ["17.08.2026", "23CSE201 C", "23ECE203 Signals"],
                ["Date & Day", "AID", "AIE"], ["18.08.2026", "22ADM101 Heritage", None]]
        self.assertEqual(table_lines(rows), ["Date & Day: 17.08.2026 | CSE: 23CSE201 C | ECE: 23ECE203 Signals",
                                             "Date & Day: 18.08.2026 | AID/AIE: 22ADM101 Heritage"])

    def test_a_scan_with_one_tall_date_cell(self):
        if not has_tesseract():
            self.skipTest("Tesseract is not installed")
        courses = ["24CSC202 Operating Systems", "18PHY602 Condensed Matter", "22MAT224 Optimization", "25CHY602 Kinetics", "22CSC301 Networks",
                   "24MAT206 Analysis", "22PHY501 Quantum Mechanics", "23FSN433 Food Safety"]
        with pymupdf.open() as pdf, pymupdf.open() as scan:
            page = pdf.new_page(width=600, height=500)
            page.draw_rect((40, 50, 160, 50 + 45 * len(courses)))
            for line, value in enumerate(("05/10/2026", "FN", "Monday")):
                page.insert_text((55, 215 + 18 * line), value, fontsize=14)
            for index, course in enumerate(courses):
                page.draw_rect((160, 50 + 45 * index, 560, 95 + 45 * index))
                page.insert_text((170, 78 + 45 * index), course, fontsize=14)
            target = scan.new_page(width=600, height=500)
            target.insert_image(target.rect, pixmap=page.get_pixmap(dpi=200))
            lines = scan_with_table(target, "eng").splitlines()
        self.assertEqual(lines, [f"05/10/2026 FN Monday | {course}" for course in courses])

    def test_a_scan_reads_the_same_way(self):
        if not has_tesseract():
            self.skipTest("Tesseract is not installed")
        with pymupdf.open() as pdf, pymupdf.open() as scan:
            picture = schedule_page(pdf).get_pixmap(dpi=200)
            page = scan.new_page(width=600, height=400)
            page.insert_image(page.rect, pixmap=picture)
            self.check(scan_with_table(page, "eng"))

    def test_calendar_days_carry_their_month(self):
        for title in ("Sep-26", "26-Sep", "September 2026"):
            rows = [["Date", "Day", "Status", "I Year", "II Year", "III Year", "Particulars"], [title, None, None, None, None, None, None],
                    ["1", "Tue", "W", "CD 57", "CD 53", "CD 49", None], ["4", "Fri", "Janmashtami", None, None, None, None]]
            with self.subTest(title):
                self.assertEqual(table_lines(rows)[1:], [
                    "Date: 1 September 2026 | Day: Tue | Status: W | I Year: CD 57 | II Year: CD 53 | III Year/Particulars: CD 49",
                    "Date: 4 September 2026 | Day: Fri | Particulars: Janmashtami"])

    def test_filler_is_not_text(self):
        for value in ("96 i 2K of 2 ok", "oh of of oe oe oe", "2 242 fe 2 2 ok a fe ok 2A oR 2K 2s a 2K", "tok Rok Ook"):
            with self.subTest(value):
                self.assertTrue(_is_noise(value))
        for value in ("23CSE301 - Machine Learning", "10 am to 1 pm", "FN & AN", "E 210 E 211", "31", "AB 1", "14/11/2026 FN Saturday"):
            with self.subTest(value):
                self.assertFalse(_is_noise(value))

    def test_a_scan_with_shaded_date_cells(self):
        with pymupdf.open() as pdf, pymupdf.open() as scan:
            page = pdf.new_page(width=600, height=400)
            for row in range(8):
                fill = (0.55, 0.55, 0.55) if row in (2, 3, 5) else None
                page.draw_rect((40, 40 + 40 * row, 140, 80 + 40 * row), fill=fill)
                page.draw_rect((140, 40 + 40 * row, 350, 80 + 40 * row))
                page.draw_rect((350, 40 + 40 * row, 560, 80 + 40 * row))
                page.insert_text((50, 65 + 40 * row), f"1{row}/08/2026", fontsize=12)
            target = scan.new_page(width=600, height=400)
            target.insert_image(target.rect, pixmap=page.get_pixmap(dpi=200))
            self.assertEqual([len(row) for row in _scan_grid(target)], [3] * 8)
            if not has_tesseract():
                self.skipTest("Tesseract is not installed")
            lines = scan_with_table(target, "eng")
        for row in range(1, 8):
            self.assertIn(f"1{row}/08/2026", lines)

    def test_a_dim_photo_of_a_page(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=600, height=400)
            for line in range(3):
                page.insert_text((40, 80 + 40 * line), "Seating plan AUDITORIUM 14.11.2026", fontsize=18)
            picture = page.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
            shade = b"".join(bytes(60 + value * (40 + 80 * x // picture.width) // 255 for x, value in
                                   enumerate(picture.samples[y * picture.stride:y * picture.stride + picture.width])) for y in range(picture.height))
            page = pdf.new_page(width=600, height=400)
            page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, picture.width, picture.height, shade, False))
            with _whitened(page) as white:
                values = white[0].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY).samples
        paper = sum(value > 250 for value in values) / len(values)
        self.assertGreater(paper, 0.9)
        self.assertLess(min(values), 160)


class CurriculumStyleTests(unittest.TestCase):
    """Row and heading styles found in the published B.Tech and M.Tech curricula."""

    def courses(self, *lines):
        return {code: (course["semester"], course["lecture_hours"], course["practical_hours"], course["credits"], course["course_name"])
                for code, course in parse_curriculum(["\n".join(lines)]).courses.items()}

    def test_hours_and_semesters(self):
        self.assertEqual(self.courses(
            "First Semester", "19EM601 FC Digital Signal Controllers 3 \u2013 0 \u2013 2 4", "2 21RA601 SC Control Systems 3 0 2 4",
            "19NT601 FC Introduction to Quantum Mechanics 300 3", "19NT602 Nanomaterials 101 7", "Credits 18", "19EM701 Late Entry 3-0-0-3",
            "Semester \u2013 II", "SC 21LIV604* Open Lab/Live-in Lab 0 0 4 2", "P 21VL799 Dissertation 14", "21VL800 Seminar on Chips 14"),
            {"19EM601": (1, 3, 2, 4, "Digital Signal Controllers"), "21RA601": (1, 3, 2, 4, "Control Systems"),
             "19NT601": (1, 3, 0, 3, "Introduction to Quantum Mechanics"), "19EM701": (None, 3, 0, 3, "Late Entry"),
             "21LIV604": (2, 0, 4, 2, "Open Lab/Live-in Lab"), "21VL799": (2, None, None, 14, "Dissertation")})

    def test_two_semesters_side_by_side(self):
        rows = ["SEMESTER I SEMESTER II", "26PHY501 Classical Mechanics 3 1 0 4 26PHY511 Quantum Mechanics II 3 1 0 4", "26PHY502 Quantum Mechanics 3 1 0 4", "I"]
        table = [["26PHY501", "Classical Mechanics", "3", "1", "0", "4", "26PHY511", "Quantum\nMechanics II", "3", "1", "0", "4"],
                 ["26PHY502", "Quantum Mechanics\nI", "3", "1", "0", "4", "", "", "", "", "", ""]]
        courses = parse_curriculum(["\n".join(rows)], [table]).courses
        self.assertEqual({code: (course["semester"], course["course_name"]) for code, course in courses.items()},
                         {"26PHY501": (1, "Classical Mechanics"), "26PHY511": (2, "Quantum Mechanics II"), "26PHY502": (None, "Quantum Mechanics I")})

    def test_other_headings_and_columns(self):
        self.assertEqual(self.courses("Table1: FIRST SEMESTER", "21SN601 SC Web Applications 2-0-2 4".replace("4", "3"), "Year II, 1st Semester",
                                      "1 23MAT106 Mathematics for Systems 1 4 3-0-2", "SEMESTER VI", "SCI DSC 23FSN101 Food Science 3 1 0 4"),
                         {"21SN601": (1, 2, 2, 3, "Web Applications"), "23MAT106": (3, 3, 2, 4, "Mathematics for Systems 1"),
                          "23FSN101": (6, 3, 0, 4, "Food Science")})

    def test_a_table_without_hours(self):
        self.assertEqual(self.courses(
            "SEMESTER III", "Cat Code Title Cr", "SCI 19MAT206 Laplace Transforms 2", "ENGG 19AEE201 Mechanics of Fluids 4", "Total 23",
            "19MAT206 LAPLACE TRANSFORMS 1-1-0-2", "Total 100", "Code Title L T P Cr", "19AEE202 Hours Are Missing Here 3"),
            {"19MAT206": (3, 1, 0, 2, "Laplace Transforms"), "19AEE201": (3, None, None, 4, "Mechanics of Fluids")})

    def test_electives_after_the_last_semester(self):
        courses = self.courses("Semester 4", "21RA799 P Dissertation 14", "Total Credits for MTech Program: 68", "21RA701 Robot Vision 3 0 0 3",
                               "Semester 1", "21RA601 Control 3 0 2 4", "Semester-1 Elective Courses", "21RA711 Drones 3 0 0 3")
        self.assertEqual({code: course[0] for code, course in courses.items()}, {"21RA799": 4, "21RA701": None, "21RA601": 1, "21RA711": None})


class TimetableTests(unittest.TestCase):
    """Heading and weekday styles found in the published timetables."""

    def classes(self, *rows):
        return [(entry["weekday"], f"{entry['starts_at']:%H:%M}", f"{entry['ends_at']:%H:%M}", entry["title"]) for entry in parse_timetable([list(rows)])]

    def test_layouts(self):
        expected = [(1, "08:50", "10:30", "23CSE211 Lab"), (1, "14:05", "14:55", "23CSE212"), (2, "10:45", "11:35", "23CSE213")]
        week = [["23CSE211 Lab", None, "Interval", "", "", "23CSE212"], ["", "", "Break", "23CSE213", "", ""]]
        plain = ["8.50 am - 9.40 am", "9.40 am - 10.30 am", "10.30 am - 10.45 am", "10.45 am - 11.35 pm", "11.35 am - 12.25 pm", "2.05 pm - 2.55 pm"]
        bare = ["08:50-09:40", "09:40-10:30", "10:30-10.45", "10:45-11:35", "11:35-12:25", "14.05- 1455"]
        split = [["8.50am", "9.40 am", "10.30 am", "10.45am", "11.35am", "2.05pm"], ["- 9.40am", "- 10.30am", "- 10.45am", "- 11.35am", "- 12.25pm", "- 2.55pm"]]
        for name, rows in (
            ("full names", [["Day", *plain], ["Monday", *week[0]], ["Tuesday", *week[1]]]),
            ("short names", [["Time", *bare], ["MON", *week[0]], ["Tue", *week[1]]]),
            ("wrapped names", [["Time", *bare], ["Monda\ny", *week[0]], ["Tuesda\ny", *week[1]]]),
            ("empty first column", [["", "Day", *plain], ["", "Monday", *week[0]], ["", "Tuesday", *week[1]]]),
            ("hours in two rows", [["Day", *split[0]], [None, *split[1]], ["Monday", *week[0]], ["Tuesday", *week[1]]]),
        ):
            with self.subTest(name):
                self.assertEqual(self.classes(*rows), expected)

    def test_room_printed_after_the_code(self):
        rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"], ["Monday", "23CSE214A 203", "23CSE214", "", ""]]
        legend = [["Course Code", "Course Name", "Venue"], ["23CSE214", "Operating Systems", "ABIII - A103"]]
        self.assertEqual([(entry["course_code"], entry["title"], entry["room"]) for entry in parse_timetable([rows, legend])],
                         [("23CSE214", "Operating Systems", "A 203"), ("23CSE214", "Operating Systems", "ABIII - A103")])

    def test_notes_in_a_cell_are_kept(self):
        rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"],
                ["Monday", "23CSE211 Discussion Hour PG Lab", "23CSE211 - Lab", "23CSE211", "23CSE211 A203"]]
        legend = [["Course Code", "Course Name", "Venue"], ["23CSE211", "Algorithms", "A103"]]
        self.assertEqual([(entry["title"], entry["room"]) for entry in parse_timetable([rows, legend])],
                         [("Algorithms – Discussion Hour", "PG Lab"), ("Algorithms (Lab)", None), ("Algorithms", "A103"), ("Algorithms", "A203")])

    def test_a_lab_has_its_own_room_and_staff(self):
        rows = [["", "Slot 1", "Slot 2", "Slot 3", "4"], ["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"],
                ["Monday", "23CSE211 - Lab", None, "23CSE211", "23CSE211 Achala"]]
        theory = [["Course Code", "Course Name", "Faculty", "Venue"], ["23CSE211", "Algorithms", "Dr. A", "A103"]]
        lab = [["Course Code", "Course Name", "Incharge Lab", "Assisting Faculty", "Venue"],
               ["23CSE211", "Algorithms", "Dr. A", "Ms. B\nDr. C D", "PG LAB"]]
        week = parse_week([rows, theory, lab], [1, 1, 2])
        self.assertEqual([(entry["title"], entry["room"], entry["helpers"], entry["details_page"]) for entry in week.entries],
                         [("Algorithms (Lab)", "PG LAB", "Ms. B; Dr. C D", 2), ("Algorithms", "A103", None, 1), ("Algorithms", "Achala", None, 1)])
        self.assertEqual([slot["number"] for slot in week.slots], [1, 2, 3, 4])

    def test_lunch_on_one_day_does_not_hide_classes_on_another(self):
        rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "11.35 - 12.25", "12.25 - 1.15", "Rooms"],
                ["Monday", "23ECE211 R3", "", "23ECE213", "Lunch Break", "R3-A403"], ["Tuesday", "", "", "Lunch Break", "23ECE212", ""]]
        week = parse_week([rows])
        self.assertEqual([(entry["weekday"], entry["course_code"], entry["room"]) for entry in week.entries],
                         [(1, "23ECE211", "A403"), (1, "23ECE213", None), (2, "23ECE212", None)])
        self.assertEqual([slot["pause"] for slot in week.slots], [[], [], [2], [1]])

    def test_turned_letters_of_the_lunch_break_are_no_class(self):
        days = ("Monday", "", ""), ("Tuesday", "eak", "23ECE212"), ("Wednesday", "ch Br", ""), ("Thursday", "Lun", "")
        rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "1.15 - 2.05", "2.05 - 2.55"],
                *([day, "23ECE211", "", lunch, after] for day, lunch, after in days)]
        week = parse_week([rows])
        self.assertEqual({entry["title"] for entry in week.entries}, {"23ECE211", "23ECE212"})
        self.assertEqual(week.slots[2]["pause"], [1, 2, 3, 4])

    def test_words_that_the_end_of_a_line_cut(self):
        rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"],
                ["Monday", "En gineering Design", "2ADM111 Glimpses of the Moon", "Data Mining MSc ABC - II Sem", "Manufacturin g Lab"]]
        self.assertEqual([entry["title"] for entry in parse_timetable([rows])],
                         ["Engineering Design", "Glimpses of the Moon", "Data Mining", "Manufacturing Lab"])

    def test_rooms_for_one_class_and_rooms_used_by_others(self):
        rows = [["", "Slot 1", "Slot 2", "Slot 3", "4"], ["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"],
                ["Monday", "23CSE214", "23CSE214", "Occupied M.Tech Class", "23CSE214 - Lab Occupied III Year Elective (Slot6)"]]
        legend = [["Course Code", "Course Name", "Venue"], ["23CSE214", "Operating Systems", "A102\nMon Slot 2 - HW Lab"]]
        self.assertEqual([(entry["title"], entry["room"]) for entry in parse_timetable([rows, legend])],
                         [("Operating Systems", "A102"), ("Operating Systems", "HW Lab"), ("Operating Systems (Lab)", None)])

    def test_a_lab_room_in_brackets(self):
        rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"], ["Monday", "23MEE215 Data Science (CP Lab II)", None, "23MEE215", ""]]
        legend = [["Course Code", "Course Name"], ["23MEE215", "Data Science"]]
        self.assertEqual([(entry["title"], entry["room"]) for entry in parse_timetable([rows, legend])],
                         [("Data Science (Lab)", "CP Lab II"), ("Data Science", None)])

    def test_teacher_and_room_inside_a_cell(self):
        """Some departments print everything in the cell instead of a list below the grid."""
        cells = {
            "23AEE214 Dr. Asha V Rao W402, AB 1": ("Avionics", "AB1 - W402", "Dr. Asha V Rao"),
            "23AEE214 AV AB2 C205": ("Avionics", "AB2 - C205", None),
            "23AEE214 Lab Dr. Asha Rao M. Tech Room, Aerospace Lab": ("Avionics (Lab)", "M. Tech Room / Aerospace Lab", "Dr. Asha Rao"),
            "23AEE214 T) (E306) & (C305)": ("Avionics – Tutorial", "E306 / C305", None),
            "23AEE214 (S4 - 3 Credits)": ("Avionics", None, None),
            "23CHE111 - Process Calculations (C 402)": ("Process Calculations", "C402", None),
            "24AT614 (II Sem M.Tech ATE)": ("24AT614 (II Sem M.Tech ATE)", None, None),
            "Mentoring IV SEM B Tech CSE B Dr M Rao Ms K Iyer Respective Cabin": ("Mentoring", "Teacher's cabin", "Dr. M Rao; Ms. K Iyer"),
            "23AEE341 Flows Dr. A Rao W401 23AEE342 Materials Dr. B Iyer W301": ("23AEE341 Flows Dr. A Rao W401 23AEE342 Materials Dr. B Iyer W301", None, None),
        }
        legend = [["Course Code", "Course Name"], ["23AEE214", "Avionics"]]
        for cell, expected in cells.items():
            with self.subTest(cell):
                rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"], ["Monday", cell, "23AEE214", "", ""]]
                entry = parse_timetable([rows, legend])[0]
                self.assertEqual((entry["title"], entry["room"], entry["faculty"]), expected)

    def test_short_names_mean_the_courses_listed_below_the_grid(self):
        legend = [["Course Code", "Course Title", "Faculty"], ["23MAT125", "Complex Analysis and Transforms", "Dr. A"],
                  ["23CSE115", "Algorithmic Thinking and Computer Programming", "Dr. B"], ["23PHY105", "Engineering Physics-A", "Dr. C"],
                  ["23PHY185", "Engineering Physics lab", "Dr. D"], ["23EEE111", "Electric Circuits", "Dr. E"],
                  ["23EEE112", "Electronic Circuits", "Dr. F"], ["23EEE181", "Electric & Electronic Circuits lab", "Dr. G"]]
        cells = {"CA & T A301": ("23MAT125", "A301"), "ATCP Lab AB2 - CP Lab D301": ("23CSE115", "AB2 - CP Lab / D301"),
                 "Engg. Phy A301": ("23PHY105", "A301"), "Engg. Physics Lab AB4": ("23PHY185", "AB4"),
                 "Electric Ckts A302": ("23EEE111", "A302"), "Elctrn Ckt A302": ("23EEE112", "A302"),
                 "23EEE112/23EEE181 Electronic Ckts Lab AB2 - EE Lab": ("23EEE181", "AB2 - EE Lab"), "CIR A203": (None, "A203")}
        for cell, expected in cells.items():
            with self.subTest(cell):
                rows = [["Day", "8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"], ["Monday", cell, "23EEE111", "", ""]]
                entry = parse_timetable([rows, legend])[0]
                self.assertEqual((entry["course_code"], entry["room"]), expected)

    def test_class_advisors(self):
        heading = [["Dept", "Class Advisors:\nDr. M Rao\nMr.S Iyer - 9999999999", "m rao@cb.amrita.edu"]]
        self.assertEqual(advisors([heading], "m_rao@cb.amrita.edu"), {"names": ["Dr. M Rao", "Mr. S Iyer"], "emails": ["m_rao@cb.amrita.edu"]})

    def test_groups_sharing_a_weekday_are_not_guessed(self):
        hours = ["8.50 - 9.40", "9.40 - 10.30", "10.45 - 11.35", "11.35 - 12.25"]
        self.assertEqual(self.classes(["Day", *hours], ["Monday", "24MCN219", "", "24MCN218", ""], [None, "24MCN215", "24MCN216", "", ""],
                                      ["Tuesday", "24MCN213", "", "", ""]), [])


class CurriculumParserTests(unittest.TestCase):
    def test_rows_take_the_semester_heading_above_them(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "curriculum.pdf"
            table_pdf(path)
            document = extract_document(path, "application/pdf", with_tables=True)
        parsed = parse_curriculum(document.rows, document.tables)
        self.assertEqual({code: (c["semester"], c["lecture_hours"], c["tutorial_hours"], c["practical_hours"], c["credits"])
                          for code, c in parsed.courses.items()},
                         {"19CSE201": (3, 2, 0, 3, 3), "19MAT201": (3, 3, 1, 0, 4), "19CSE211": (4, 3, 0, 0, 3)})
        self.assertEqual(parsed.courses["19CSE201"]["course_name"], "Advanced Programming")
        # The unreadable row is reported, not guessed.
        self.assertEqual(parsed.skipped_rows, 1)

    def test_wrapped_name_is_completed_from_the_table(self):
        parsed = parse_curriculum(["SEMESTER V\n19CSE301 Object Oriented 3 0 0 3\nSoftware Engineering"],
                                  [[["19CSE301", "Object Oriented\nSoftware Engineering", "3", "0", "0", "3"]]])
        self.assertEqual(parsed.courses["19CSE301"]["course_name"], "Object Oriented Software Engineering")
        self.assertEqual(parsed.courses["19CSE301"]["semester"], 5)

    def test_real_layouts_from_the_2023_curriculum(self):
        # Row shapes copied from the published CSE 2023 curriculum.
        parsed = parse_curriculum([
            "Semester V\nCSE 23CSE301 Machine Learning 3-0-2 4 70:30\nENGG Professional Elective II 3-0-0 3\n"
            "HUM 23LSE301 Life Skills for Engineers III 1 0 2 2 50:50\nHUM 23ENV300 Environmental Science P/F\n"
            "Professional Electives\nElectives in Data Science\n23CSE351 Foundations of Data Science 3-0-0 3 70:30\n"
            "Professional Electives for Other Branches\n23CSE481 Principles of Networks 3-0-0 3\n"
            "List of courses in Amrita Value Programme I & II\n22AVP201 Message of the Gita 1-0-0 1\n"
            "FREE ELECTIVES\n23CUL230 Achieving Excellence 2-0-0 2"])
        facts = {code: (c["semester"], c["course_type"], c["credits"], c["elective_group_id"]) for code, c in parsed.courses.items()}
        self.assertEqual(facts, {
            "23CSE301": (5, None, 4, None), "23LSE301": (5, None, 2, None), "23ENV300": (5, None, None, None),
            "23CSE351": (None, "PE", 3, "Electives in Data Science"), "23CSE481": (None, None, 3, "Electives for Other Branches"),
            "22AVP201": (None, None, 1, None), "23CUL230": (None, "NPE", 2, "Open Electives")})

    def test_electives_have_no_invented_semester(self):
        parsed = parse_curriculum(["SEMESTER VI\nPROFESSIONAL ELECTIVES\n19CSE431 Information Retrieval 3 0 0 3"])
        self.assertIsNone(parsed.courses["19CSE431"]["semester"])
        self.assertEqual(parsed.courses["19CSE431"]["course_type"], "PE")


class ExtractionTests(unittest.TestCase):
    def test_damaged_and_empty_pdfs_give_a_clear_error(self):
        with tempfile.TemporaryDirectory() as folder:
            damaged, blank = Path(folder) / "damaged.pdf", Path(folder) / "blank.pdf"
            damaged.write_bytes(b"%PDF-1.7 not really a pdf")
            with pymupdf.open() as pdf:
                pdf.new_page()
                pdf.save(blank)
            for path in (damaged, blank):
                with self.subTest(path=path.name), self.assertRaises(ExtractionError):
                    extract_document(path, "application/pdf")


    def test_a_page_that_was_scanned_sideways_reads_like_any_other(self):
        said = ["First line of the page", "Second line with words", "Third line at the end"]
        for turned in (0, 90, 180, 270):
            across = turned in (90, 270)
            with self.subTest(turned), tempfile.TemporaryDirectory() as folder, pymupdf.open() as pdf:
                page = pdf.new_page(width=842 if across else 595, height=595 if across else 842)
                page.set_rotation(turned)
                for number, line in enumerate(said):
                    page.insert_text(pymupdf.Point(72, 72 + 30 * number) * page.derotation_matrix, line, rotate=turned)
                path = Path(folder) / "turned.pdf"
                pdf.save(path)
                read = extract_document(path, "application/pdf", with_layout=True)
                self.assertEqual(read.rows[0].splitlines(), said)
                self.assertEqual(read.layout[0].splitlines(), said)
                lines = read_lines(path, "application/pdf", 0).lines
                self.assertEqual([line.text for line in lines], said)


class NoticeParserTests(unittest.TestCase):
    def test_dates_in_common_formats(self):
        self.assertEqual(find_dates("on 15th January 2027, 16/01/2027, 2027-01-17, January 18, 2027 and 31.02.2027"),
                         [date(2027, 1, 15), date(2027, 1, 16), date(2027, 1, 17), date(2027, 1, 18)])

    def test_deadline_is_proposed_only_when_unambiguous(self):
        found = notice_candidates(["Date: 2 January 2027\nSubmit the form by 12 January 2027\nsubmit  the FORM by 12 January 2027\n"
                                   "Pay fees between 13/01/2027 and 20/01/2027"])
        self.assertEqual([(a["description"], a["deadline"]) for a in found["actions"]],
                         [("Submit the form by 12 January 2027", "2027-01-12"),
                          ("Pay fees between 13/01/2027 and 20/01/2027", "2027-01-20")])
        self.assertEqual(found["issue_date_candidate"], "2027-01-02")
        self.assertFalse(found["verified"])

    def test_unrelated_dates_on_one_line_propose_no_deadline(self):
        found = notice_candidates(["Submit form A by 12 January 2027 or form B by 14 January 2027"])
        self.assertIsNone(found["actions"][0]["deadline"])

    def test_deadlines_survive_other_wording_and_line_wraps(self):
        found = notice_candidates(["Date: 2 January 2027\nReturn all borrowed books by 8 January 2027.\n"
                                   "Last date for hostel renewal: 9 January 2027\nStudents must complete the survey by\n"
                                   "10 January 2027.\nThe library opened on 1 January 2020."])
        self.assertEqual([a["deadline"] for a in found["actions"]], ["2027-01-08", "2027-01-09", "2027-01-10"])


if __name__ == "__main__":
    unittest.main()


class PersonNameTests(unittest.TestCase):
    def test_full_stops_stand_where_they_belong(self):
        for printed, meant in (
            ("Dr. Asha .V", "Dr. Asha V"),
            ("Dr.Asha. V", "Dr. Asha V"),
            ("Dr. Asha . S. Nair", "Dr. Asha S. Nair"),
            ("Mr.Ravi.A.K.", "Mr. Ravi A. K"),
            ("Ms.Meera.D; Dr. T Senthil", "Ms. Meera D; Dr. T Senthil"),
            ("Prof. Asha", "Prof. Asha"),
            ("Dr. R. Ravi", "Dr. R. Ravi"),
        ):
            with self.subTest(printed):
                self.assertEqual(person_name(printed), meant)
