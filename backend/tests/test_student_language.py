"""Shorthand that students type."""
import unittest

from app.services.course_facts import _which_programme
from app.services.exam_facts import schedule_rows
from app.services.student_language import initials, mentions, possible_initials, semester_of, with_plain_semester, year_of
from app.services.timetable_facts import _at, _named


class StudentLanguageTests(unittest.TestCase):
    def test_semesters_and_years(self):
        for words in ("cseb sem 4", "4th sem", "IV semester", "s4 cse", "semester-4", "sem4"):
            self.assertEqual(semester_of(words), 4, words)
        for words in ("mid sem dates", "this semester", "s", "windows 7"):
            self.assertIsNone(semester_of(words), words)
        self.assertEqual((year_of("2nd year cse"), year_of("final year"), year_of("2023")), (2, 4, None))
        self.assertEqual(with_plain_semester("cse 2023 4th sem subjects"), "cse 2023  semester 4  subjects")

    def test_programme_codes(self):
        self.assertTrue(mentions("CSE", "cse 2023"))
        self.assertFalse(mentions("ARE", "what are the electives"))
        self.assertTrue(mentions("ARE", "ARE electives"))
        for words, expected in (("cseb monday", (True, "B")), ("CSE section c", (True, "C")), ("cse-a", (True, "A")),
                                ("cse monday", (True, None)), ("computer science b", (True, "B")), ("ece b", (False, None))):
            self.assertEqual(_named("CSE", words), expected, words)

    def test_course_initials(self):
        self.assertIn("daa", initials("Design and Analysis of Algorithms"))
        self.assertIn("os", initials("Operating Systems (Lab)"))
        self.assertIn("dbms", initials("Database Management Systems"))
        self.assertEqual(initials("Chemistry"), set())
        self.assertEqual(possible_initials("when is the os end sem exam"), ["os"])

    def test_exam_rows_name_every_programme(self):
        rows = schedule_rows("Date & Day: 17.08.2026 Monday Slot 3 | EEE/ELC: 23EEE201 Signals | cYs: 22ADM7211 Leadership\n"
                             "Date, Day & Session: 26/10/2026 FN Monday | AIM: unreadable | CSE: 23CSE301-Compilers\nTiming: Slot 3 : 02:30 PM to 04:30 PM")
        self.assertEqual([(str(row["date"]), row["session"], sorted(row["programmes"]), row["course"]) for row in rows], [
            ("2026-08-17", "Slot 3, 02:30 PM to 04:30 PM", ["EEE", "ELC"], "23EEE201 Signals"),
            ("2026-08-17", "Slot 3, 02:30 PM to 04:30 PM", ["CYS"], "22ADM7211 Leadership"),
            ("2026-10-26", "Forenoon", ["CSE"], "23CSE301-Compilers")])

    def test_clock_times(self):
        self.assertEqual([str(_at(words)) for words in ("at 2", "at 10:45", "2 pm", "11.35", "sem 4")], ["14:00:00", "10:45:00", "14:00:00", "11:35:00", "None"])

    def test_unclear_programme_offers_choices(self):
        rows = [{"department_code": code, "regulation_year": year} for code, year in (("MTECH-X", "2024"), ("ECE", "2023"), ("CSE", "2019"), ("CSE", "2023"))]
        self.assertEqual(_which_programme(rows, "daa credits?")["suggestions"][:3], ["daa credits (CSE 2023)", "daa credits (CSE 2019)", "daa credits (ECE 2023)"])
