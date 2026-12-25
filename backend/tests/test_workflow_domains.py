"""Curriculum, notice, and question-paper journeys over HTTP."""
import unittest
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from workflow_support import WorkflowTestCase

CURRICULUM = """SEMESTER III
19CSE201 Advanced Programming 2 0 3 3
19CSE202 Database Management Systems 3 0 2 4
SEMESTER IV
19CSE211 Computer Organization 3 0 0 3
19CSE201 Advanced Programming 2-0-3-3
Pre-Requisite(s): 19CSE100
Unit 1 Foundations
Pointers and dynamic memory."""


class CurriculumWorkflowTests(WorkflowTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.document, _ = await self.upload(self.dept_admin, "curriculum.txt", "curriculum", CURRICULUM, regulation_year="2019")

    async def ask(self, query, user=None, **extra):
        return await self.call("POST", "/ask", user or self.student, json={"query": query, **extra})

    async def test_upload_creates_scoped_unverified_courses(self):
        listed = await self.call("GET", "/curriculum/courses", self.student)
        self.assertEqual([(c["course_code"], c["semester"], c["credits"], c["verified"]) for c in listed["courses"]],
                         [("19CSE201", 3, 3, False), ("19CSE202", 3, 4, False), ("19CSE211", 4, 3, False)])
        self.assertEqual((await self.call("GET", "/curriculum/courses?q=database", self.student))["total"], 1)
        self.assertEqual((await self.call("GET", "/curriculum/courses?q=%25", self.student))["total"], 0)
        self.assertEqual((await self.call("GET", "/curriculum/courses", self.outsider))["total"], 0)
        await self.call("GET", "/curriculum/courses/19CSE201", self.outsider, 404)
        other_regulation = await self.user("student", self.dept, "2023")
        await self.call("GET", "/curriculum/courses/19CSE201", other_regulation, 404)

    async def test_exact_facts_come_from_rows_with_a_citation(self):
        answer = await self.ask("How many credits does Database Management Systems have?")
        self.assertIn("carries 4 credits", answer["answer"])
        self.assertEqual((answer["mode"], answer["confidence"]), ("structured", "medium"))
        self.assertTrue(answer["warnings"])
        self.assertEqual(answer["citations"][0]["document_id"], self.document)
        self.assertIn("19CSE100", (await self.ask("prerequisites of 19cse201"))["answer"])
        self.assertIn("lists 2 courses", (await self.ask("list the courses in semester 3"))["answer"])
        self.assertIn("dynamic memory", (await self.ask("syllabus of 19CSE201"))["answer"])
        self.assertTrue((await self.ask("How many credits does 19CSE202 have?", self.outsider))["abstained"])

    async def test_electives_are_listed_from_course_rows(self):
        await self.upload(self.dept_admin, "electives.txt", "curriculum",
                          "PROFESSIONAL ELECTIVES\n19CSE431 Information Retrieval 3 0 0 3\nOPEN ELECTIVES\n19OEL231 Creative Writing 2 0 0 2",
                          regulation_year="2019")
        listed = (await self.ask("Which electives are available?"))["answer"]
        self.assertIn("19CSE431", listed)
        self.assertIn("19OEL231", listed)
        self.assertNotIn("19OEL231", (await self.ask("List the professional electives"))["answer"])
        self.assertTrue((await self.ask("Which electives are available?", self.outsider))["abstained"])

    async def test_short_question_needs_every_term(self):
        await self.upload(self.dept_admin, "finance.txt", "curriculum", "Working capital and capital budgeting", regulation_year="2019")
        self.assertTrue((await self.ask("working capital"))["citations"])
        unrelated = await self.ask("What is the capital of Japan?")
        self.assertTrue(unrelated["abstained"])
        self.assertEqual(unrelated["citations"], [])

    async def test_withdrawn_document_leaves_every_answer(self):
        path = f"/admin/documents/{self.document}/status"
        await self.call("PATCH", path, self.student, 403, json={"status": "discarded"})
        await self.call("PATCH", path, self.dept_admin, json={"status": "discarded"})
        self.assertEqual((await self.call("GET", "/curriculum/courses", self.student))["total"], 0)
        self.assertTrue((await self.ask("How many credits does 19CSE202 have?"))["abstained"])
        await self.call("POST", f"/admin/documents/{self.document}/retry", self.dept_admin, 202)
        await self.process(self.document)
        self.assertEqual((await self.call("GET", "/curriculum/courses", self.student))["total"], 3)

    async def test_review_corrects_and_verified_rows_survive_reprocessing(self):
        course = (await self.call("GET", "/curriculum/courses/19CSE202", self.student))["id"]
        await self.call("PATCH", f"/admin/curriculum/courses/{course}", self.student, 403, json={"credits": 9})
        await self.call("PATCH", f"/admin/curriculum/courses/{course}", self.dept_admin, 422, json={"course_code": "X"})
        await self.call("PATCH", f"/admin/curriculum/courses/{course}", self.dept_admin, json={"credits": 5})
        # Rows from an earlier, poorer read: only the verified one may outlive the next read.
        await self.execute("UPDATE curriculum_courses SET course_code='19OLD001' WHERE document_id=:doc AND course_code='19CSE211'", doc=self.document)
        await self.execute("UPDATE curriculum_courses SET course_code='19OLD002',verified=true WHERE document_id=:doc AND course_code='19CSE201'", doc=self.document)
        await self.call("POST", f"/admin/documents/{self.document}/retry", self.dept_admin, 202)
        await self.process(self.document)
        listed = await self.call("GET", "/curriculum/courses", self.student)
        self.assertEqual(sorted(course["course_code"] for course in listed["courses"]), ["19CSE201", "19CSE202", "19CSE211", "19OLD002"])
        answer = await self.ask("credits for 19CSE202")
        self.assertIn("5 credits", answer["answer"])
        self.assertEqual((answer["confidence"], answer["warnings"]), ("high", []))
        verified = await self.call("POST", f"/admin/documents/{self.document}/curriculum/verify", self.dept_admin)
        self.assertEqual(verified["verified"], 2)

    async def test_conflicting_sources_abstain(self):
        await self.upload(self.dept_admin, "second.txt", "curriculum", "SEMESTER III\n19CSE202 Database Management Systems 3 0 0 3",
                          regulation_year="2019")
        answer = await self.ask("credits for 19CSE202")
        self.assertTrue(answer["abstained"])
        self.assertEqual(len(answer["citations"]), 2)

    async def test_generated_answer_is_limited_to_retrieved_evidence(self):
        async def generate(query, evidence):
            self.assertTrue(all(str(item["document_id"]) == self.document for item in evidence))
            return {"answer": "It covers pointers.", "abstained": False, "citation_chunk_ids": [str(evidence[0]["chunk_id"])], "confidence": "high"}
        with patch("app.api.v1.data.answer_from_evidence", new=generate):
            answer = await self.ask("explain where pointers and dynamic memory are taught")
            self.assertEqual((answer["answer"], answer["mode"], len(answer["citations"])), ("It covers pointers.", "generated", 1))
            self.assertTrue((await self.ask("pointers and dynamic memory", self.outsider))["abstained"])
        with patch("app.api.v1.data.answer_from_evidence", new=AsyncMock(side_effect=ValueError("bad citation"))):
            answer = await self.ask("explain where pointers and dynamic memory are taught")
        self.assertIsNone(answer["answer"])
        self.assertNotIn("bad citation", str(answer))


    async def test_short_schedules_are_read_whole(self):
        rows = [f"Date: {day}.08.2026 | Hall {day} | " + "Invigilators report early. " * 45 for day in range(17, 23)]
        document, _ = await self.upload(self.platform, "schedule.txt", "campus", "Zephyrine schedule\n" + "\n".join(rows), title="Zephyrine midterm")
        await self.execute("UPDATE documents SET permitted_roles=permitted_roles || '[\"public\"]' WHERE id=:id", id=UUID(document))
        seen = []

        async def generate(query, evidence):
            seen.extend(evidence)
            return {"answer": "Dates.", "abstained": False, "citation_chunk_ids": [str(evidence[0]["chunk_id"])], "confidence": "high"}
        with patch("app.api.v1.data.answer_from_evidence", new=generate):
            await self.ask("zephyrine midterm on 17.08.2026 hall")
        content = " ".join(item["content"] for item in seen if str(item["document_id"]) == document)
        self.assertEqual([day for day in range(17, 23) if f"{day}.08.2026" not in content], [])
        self.assertEqual(len({item["chunk_id"] for item in seen}), len(seen))


class NoticeWorkflowTests(WorkflowTestCase):
    async def notice(self, title, deadline="12 January 2099"):
        document, result = await self.upload(self.dept_admin, "notice.txt", "notice",
                                             f"{title}\nSubmit the form by {deadline}\n submit  the FORM by {deadline}\nAttend the briefing")
        self.assertEqual(result["status"], "text_extracted")
        queue = await self.call("GET", "/admin/notices", self.dept_admin)
        return next(item for item in queue["items"] if item["document_id"] == document)

    async def verify(self, notice, expected=200, user=None, **body):
        return await self.call("POST", f"/admin/notices/{notice['id']}/verify", user or self.dept_admin, expected,
                               json={"action": "approve", **body})

    async def visible(self, user=None):
        return [item["id"] for item in (await self.call("GET", "/notices", user or self.student))["notices"]]

    async def test_candidate_is_hidden_until_verified_then_reaches_the_calendar(self):
        notice = await self.notice("Exam registration")
        self.assertEqual(len(notice["actions"]), 2)
        self.assertEqual(await self.visible(), [])
        await self.call("GET", f"/documents/{notice['document_id']}/file", self.student, 404)
        self.assertEqual((await self.call("POST", "/search", self.student, json={"query": "exam registration form"}))["results"], [])
        await self.verify(notice, 403, user=self.student)
        submit = next(a for a in notice["actions"] if a["deadline"])
        await self.verify(notice, corrections={"issue_date": "2098-12-01", "effective_date": "2098-12-02"},
                          action_corrections=[{"id": submit["id"], "deadline": "2099-01-20"}], verified_action_ids=[submit["id"]])
        self.assertEqual(await self.visible(), [notice["id"]])
        self.assertEqual(await self.visible(self.outsider), [])
        await self.call("GET", f"/notices/{notice['id']}", self.outsider, 404)
        detail = await self.call("GET", f"/notices/{notice['id']}", self.student)
        self.assertEqual([a["deadline"] for a in detail["actions"]], ["2099-01-20"])
        self.assertEqual([set(a) for a in detail["unverified_actions"]], [{"action_description"}])
        events = await self.call("GET", "/calendar/events?from_date=2099-01-20&to_date=2099-01-20", self.student)
        self.assertEqual(events["total"], 1)
        answer = await self.call("POST", "/ask", self.student, json={"query": "exam registration form", "module": "notice"})
        self.assertEqual(answer["notices"][0]["verified_actions"][0]["deadline"], "2099-01-20")
        self.assertTrue(answer["warnings"])
        history = await self.call("GET", f"/notices/{notice['id']}/history", self.dept_admin)
        self.assertEqual([event["action"] for event in history["events"]], ["notice.verified"])

    async def test_rejection_needs_a_reason_and_is_final_until_reprocessed(self):
        notice = await self.notice("Draft notice")
        await self.verify(notice, 422, action="reject")
        await self.verify(notice, action="reject", rejection_reason="Not issued by the office")
        await self.verify(notice, 409)
        await self.call("POST", f"/admin/documents/{notice['document_id']}/retry", self.dept_admin, 202)
        await self.process(notice["document_id"])
        await self.verify(notice)
        self.assertEqual(await self.visible(), [notice["id"]])

    async def test_new_version_replaces_the_old_one_and_shows_conflicts_first(self):
        first = await self.notice("Hostel fee payment deadline")
        await self.verify(first, verified_action_ids=[a["id"] for a in first["actions"] if a["deadline"]])
        second = await self.notice("Hostel fee payment deadline revised", "20 February 2099")
        self.assertEqual([item["id"] for item in second["possible_conflicts"]], [first["id"]])
        await self.verify(second, corrections={"supersedes_id": first["id"]})
        self.assertEqual(await self.visible(), [second["id"]])
        await self.verify(first, 409)
        self.assertEqual((await self.call("GET", "/calendar/events?from_date=2099-01-12&to_date=2099-01-12", self.student))["total"], 0)
        for item in (first, second):
            chain = await self.call("GET", f"/notices/{item['id']}/history", self.dept_admin)
            self.assertEqual([row["id"] for row in chain["history"]], [first["id"], second["id"]])
        await self.call("POST", f"/admin/documents/{first['document_id']}/notice", self.dept_admin, 422,
                        json={"title": "loop", "supersedes_id": second["id"]})

    async def test_reprocessing_refreshes_an_unreviewed_deadline(self):
        document, _ = await self.upload(self.dept_admin, "window.txt", "notice",
                                        "ELECTIVE CHANGE\nThe form will be available from 22 June 2027 to 24 June 2027.\nSubmit the form online.")
        deadline = ("SELECT max(a.deadline)::text FROM notice_actions a JOIN notices n ON n.id=a.notice_id "
                    "WHERE n.document_id=CAST(:document AS uuid)")
        self.assertEqual(await self.scalar(deadline, document=document), "2027-06-24")
        await self.execute("UPDATE notice_actions SET deadline=NULL WHERE notice_id IN "
                           "(SELECT id FROM notices WHERE document_id=CAST(:document AS uuid))", document=document)
        await self.call("POST", f"/admin/documents/{document}/retry", self.dept_admin, 202)
        await self.process(document)
        self.assertEqual(await self.scalar(deadline, document=document), "2027-06-24")

    async def test_reviewer_adds_an_action_that_extraction_missed(self):
        notice = await self.notice("Hostel renewal")
        await self.verify(notice, 422, added_actions=[{"action_description": "", "deadline": None}])
        await self.verify(notice, 409, added_actions=[{"action_description": notice["actions"][0]["action_description"]}])
        await self.verify(notice, added_actions=[{"action_description": "Meet the warden", "deadline": "2099-01-09"}])
        shown = await self.call("GET", f"/notices/{notice['id']}", self.student)
        self.assertEqual([(a["action_description"], a["deadline"]) for a in shown["actions"]], [("Meet the warden", "2099-01-09")])
        events = await self.call("GET", "/calendar/events?from_date=2099-01-01&to_date=2099-01-31", self.student)
        self.assertIn("Meet the warden", [event["description"] for event in events["events"]])

    async def test_notice_import_and_department_isolation(self):
        notice = await self.notice("Placement drive")
        await self.call("POST", f"/admin/documents/{notice['document_id']}/notice", self.dept_admin,
                        json={"title": "Placement drive 2099", "actions": [{"action_description": "Register", "deadline": "2099-03-01"}]})
        other_admin = await self.user("department_admin", self.other)
        self.assertEqual((await self.call("GET", "/admin/notices", other_admin))["total"], 0)
        await self.verify(notice, 403, user=other_admin)
        await self.call("GET", f"/notices/{notice['id']}/history", other_admin, 403)
        await self.verify(notice, 422, corrections={"issue_date": "2099-05-01", "expiry_date": str(date(2099, 5, 1) - timedelta(days=1))})


class QuestionPaperWorkflowTests(WorkflowTestCase):
    async def test_paper_is_searchable_by_topic_code_and_filters(self):
        paper = (f"Ref {uuid4().hex}\nB.Tech End Semester Examination, December 2023\n19CSE201 Advanced Programming\n1. Define a pointer. [2]\n"
                 "2. Explain dynamic memory allocation. [10]\n").encode()
        document, _ = await self.upload(self.dept_admin, "paper.txt", "pyq", paper)

        async def find(user=None, **body):
            return (await self.call("POST", "/pyq/search", user or self.student, json=body))["questions"]

        found = await find(query="how is memory allocated dynamically")
        self.assertEqual([(q["question_number"], q["marks"], q["academic_year"], q["page_number"], q["document_id"]) for q in found],
                         [("2", 10, 2023, 1, document)])
        self.assertEqual(len(await find(query="19cse201")), 2)
        self.assertEqual(len(await find()), 2)
        self.assertEqual(len(await find(marks_min=5)), 1)
        self.assertEqual(await find(academic_year_from=2024), [])
        self.assertEqual(await find(self.outsider, query="pointer"), [])
        paper_id = found[0]["paper_id"]
        await self.call("PATCH", f"/admin/pyq/papers/{paper_id}", self.student, 403, json={"semester": 3})
        await self.call("PATCH", f"/admin/pyq/papers/{paper_id}", self.dept_admin, json={"semester": 3})
        self.assertEqual(len(await find(semester=3)), 2)
        # Reprocessing adds nothing and keeps the correction.
        await self.call("POST", f"/admin/documents/{document}/retry", self.dept_admin, 202)
        await self.process(document)
        self.assertEqual(len(await find(semester=3)), 2)


if __name__ == "__main__":
    unittest.main()
