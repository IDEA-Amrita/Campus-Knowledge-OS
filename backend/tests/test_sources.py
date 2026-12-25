"""Intranet connector parsing, polite fetching, and the discover-import-refresh cycle."""
from datetime import date
import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pymupdf

from app.connectors.base import PoliteClient, SourceUnavailable
from app.connectors.intranet import (HOST, IntranetConnector, _regulation_year, parse_circulars, parse_curricula, programme_code,
                                     programme_slug)
from app.workers import sources
from workflow_support import WorkflowTestCase

# Shapes copied from the live pages on 25 December 2026, with shortened content.
HOME = '<a href="/academics/undergraduate">UG</a><a href="/circulars/2025">Old</a><a href="https://intranet.cb.amrita.edu/circulars/2026">Circulars</a>'
CIRCULARS = """<a href="/2026/calendar/Menu.pdf">Menu link</a><ul>
<li class="list-group-item">20-11-2026 <span class="badge">NEW</span><a href="/2026/Circular/Elective.pdf">Elective Change (Sem 4)</a></li>
<li class="list-group-item">13-11-2026 <a href="https://status.cloud.microsoft/">Service Health</a></li>
<li class="list-group-item">15-08-2026 <a href="/2026/Circular/80th.pdf">80<sup>th</sup> Independence Day</a></li></ul>"""
CURRICULA = """<ul><li><a href="/a/BTech_Regulations_2019_Syllabus.pdf">B. Tech-2019 REGULATIONS</a></li>
<li><a href="/2025/Syllabus/CSE-2019.pdf">B.TECH. COMPUTER SCIENCE AND ENGINEERING - 2019</a></li>
<li><a href="/2025/Syllabus/Chem.pdf">B.TECH. CHEMICAL ENGINEERING</a></li></ul>
<p><a href="#2023Btech"><strong>2023 B.Tech Curriculum</strong></a></p>
<ul><li><a href="/2025/Syllabus/CSE-2023.pdf">B.TECH. COMPUTER SCIENCE AND ENGINEERING</a></li></ul>"""


def pdf(*lines: str) -> bytes:
    with pymupdf.open() as document:
        document.new_page().insert_text((60, 60), list(lines))
        return document.tobytes()


class Site:
    """A stand-in for the intranet that records requests."""

    def __init__(self, pages: dict):
        self.pages, self.requests = pages, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        value = self.pages.get(request.url.path, 404)
        if isinstance(value, httpx.Response):
            return value
        if isinstance(value, int):
            return httpx.Response(value)
        body = value if isinstance(value, bytes) else value.encode()
        etag = f'"{hash(body)}"'
        if request.headers.get("if-none-match") == etag:
            return httpx.Response(304)
        return httpx.Response(200, content=body, headers={"etag": etag})

    def client(self, max_bytes: int = 1_000_000) -> PoliteClient:
        return PoliteClient(HOST, max_bytes=max_bytes, transport=httpx.MockTransport(self), interval=0)


class ConnectorTests(unittest.IsolatedAsyncioTestCase):
    def test_circulars_need_a_listed_date_and_a_file_on_the_site(self):
        found = parse_circulars(CIRCULARS, Site({}).client())
        self.assertEqual([(i.url, i.title, i.published_on) for i in found], [
            (f"https://{HOST}/2026/Circular/Elective.pdf", "Elective Change (Sem 4)", date(2026, 11, 20)),
            (f"https://{HOST}/2026/Circular/80th.pdf", "80th Independence Day", date(2026, 8, 15))])

    def test_programme_and_year_are_suggested_only_when_stated(self):
        found = parse_curricula(CURRICULA, Site({}).client())
        self.assertEqual([(i.department_code, i.regulation_year) for i in found], [("CSE", "2019"), ("CHE", None), ("CSE", "2023")])
        self.assertEqual(programme_code("B.TECH. COMPUTER SCIENCE AND ENGINEERING(CYBER SECURITY)"), "CYS")
        self.assertEqual(programme_code("B.TECH ARTIFICIAL INTELLIGENCE AND DATA SCIENCE (MEDICAL ENGINEERING)"), "AIM")
        self.assertIsNone(programme_code("B.TECH ARTIFICIAL INTELLIGENCE AND DATA SCIENCE (SOMETHING NEW)"))
        for title, slug in (("M.TECH - VLSI DESIGN", "MTECH-VLSI-DESIGN"), ("INTEGRATED MSC CHEMISTRY-2022", "IMSC-CHEMISTRY"), ("BSW (Hon.) 2024", "BSW"),
                            ("M.TECH - COMMUNICATION ENGINEERING AND SIGNAL PROCESSING", "MTECH-COMM-ENGI-SIGN"), ("New Electives", None), ("M.TECH -", None)):
            with self.subTest(title):
                self.assertEqual(programme_slug(title), slug)
        url = f"https://{HOST}/2026/Syllabus/"
        self.assertEqual([_regulation_year("M.TECH VLSI", url + name) for name in ("MTech-VLSI-2024.pdf", "MTech-VLSI.pdf", "Defence_11.10.2021.pdf")],
                         ["2024", None, None])
        self.assertIsNone(programme_code("MSc COMPUTER SCIENCE AND ENGINEERING"))

    async def test_whole_site_is_sorted_and_past_years_are_kept_apart(self):
        body = '<article><div class="field--name-body">{}</div></article>'
        schedule = body.format('<h3>2023 Admissions</h3><table><tr><th>Program</th><th>Midterm</th></tr><tr><td>B.Tech</td>'
                               '<td><span>NEW</span><a href="/x/BTech.pdf">Download</a></td></tr></table>')
        site = Site({
            "/robots.txt": "User-agent: *\nDisallow: /admin/",
            "/": '<a href="/exam-cell">Exams</a><a href="/resources/transport">Bus</a><a href="/admin/x">No</a><a href="/hr">No</a>'
                 '<a href="/2026/Dress_Code.pdf">Dress code</a><a href="/c/Fee.pdf">Fee notice</a><a href="/circulars/2026">C</a><a href="https://other.example/a.pdf">Elsewhere</a>',
            "/exam-cell": body.format('<a href="/exam-cell/schedule-2026-2027">Now</a><a href="/exam-cell/schedule-2024-2025">Then</a>'),
            "/exam-cell/schedule-2026-2027": f"<title>Schedule 2026-2027 | Site</title>{schedule}",
            "/exam-cell/schedule-2024-2025": f"<title>Schedule 2024-2025 | Site</title>{schedule.replace('/x/', '/old/')}",
            "/circulars/2026": '<li>20-11-2026 <a href="/c/Fee.pdf">Fee payment</a></li>',
            "/resources/transport": "<title>Bus routes | Site</title>" + body.format("<p>" + "Buses leave the campus at five. " * 10 + "</p>"),
            "/TimeTable/": '<option value="2026_27" selected=\'selected\'><select name="drop_1"><option value="BTech"></select>',
            "/TimeTable/funcTimeTable.php": '<option value="CIV">CIV</option>',
            "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVA2.pdf": b"x", "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVB2.pdf": b"x",
            # The real server answers a missing file this way.
            "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVC2.pdf": httpx.Response(200, html="<title>View Time Table</title>")})
        async with site.client() as client:
            found = {item.url.removeprefix(f"https://{HOST}"): item for item in await IntranetConnector(client, date(2026, 12, 25)).discover()}
        self.assertEqual({path: item.category for path, item in found.items()}, {
            "/c/Fee.pdf": "circulars", "/2026/Dress_Code.pdf": "campus", "/x/BTech.pdf": "exams", "/old/BTech.pdf": "archive", "/resources/transport": "campus",
            "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVA2.pdf": "timetables", "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVB2.pdf": "timetables"})
        self.assertEqual(found["/x/BTech.pdf"].title, "Schedule 2026-2027 \u00b7 2023 Admissions \u00b7 B.Tech \u00b7 Midterm")
        timetable = found["/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVB2.pdf"]
        self.assertEqual((timetable.department_code, timetable.details["cohort"], timetable.details["semester"]), ("CIE", "BTech CIV B", 2))
        self.assertFalse({"/admin/x", "/hr"} & {request.url.path for request in site.requests})

    async def test_client_stays_on_the_site_and_obeys_its_rules(self):
        site = Site({"/robots.txt": "User-agent: *\nDisallow: /admin/", "/admin/x": "secret", "/big": b"x" * 50,
                     "/login": httpx.Response(302, headers={"location": "https://login.example.com/"}), "/private": 403})
        async with site.client(max_bytes=40) as client:
            for path, reason in (("/admin/x", "robots"), ("/big", "larger"), ("/login", "another site"), ("/private", "sign-in"),
                                 ("https://169.254.169.254/latest", "outside"), ("https://intranet.cb.amrita.edu.evil.test/", "outside")):
                with self.subTest(path), self.assertRaisesRegex(SourceUnavailable, reason):
                    await client.fetch(path)
        self.assertNotIn("/admin/x", [r.url.path for r in site.requests])
        self.assertEqual({r.url.host for r in site.requests}, {HOST})


class SourceWorkflowTests(WorkflowTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        # Unique content, because identical files are stored once.
        self.tag = uuid4().hex
        self.notice_path, self.course_path = "/2026/Circular/Elective.pdf", "/2025/Syllabus/CSE-2023.pdf"
        await self.execute_as_owner("DELETE FROM source_items")
        await self.execute_as_owner("DELETE FROM sources")
        self.site = Site({"/": HOME, "/circulars/2026": CIRCULARS, "/academics/undergraduate": CURRICULA,
                          self.notice_path: pdf("Elective change", "Submit the form by 5 January 2099.", self.tag),
                          "/2026/Circular/80th.pdf": 500,
                          self.course_path: pdf("SEMESTER I", "23CSE101 Computational Problem Solving 3-0-2 4 70:30", self.tag)})
        self.queued = AsyncMock()
        for item in (patch.object(sources, "open_client", lambda key: self.site.client()),
                     patch("app.api.v1.source_admin._queue", new=self.queued)):
            item.start()
            self.addCleanup(item.stop)

    async def sync(self):
        await self.call("POST", "/admin/sources/amrita_intranet/sync", self.platform, 202)
        return await sources._sync("amrita_intranet")

    async def items(self, **filters):
        listed = await self.call("GET", "/admin/sources/amrita_intranet/items", self.platform, params=filters)
        return {item["url"].removeprefix(f"https://{HOST}"): item for item in listed["items"]}

    async def test_sync_imports_circulars_for_review_and_is_repeatable(self):
        await self.call("POST", "/admin/sources/amrita_intranet/sync", self.dept_admin, 403)
        result = await self.sync()
        self.assertEqual((result["status"], result["imported"], result["failed"]), ("completed", 1, 1))
        items = await self.items()
        self.assertEqual({path: item["state"] for path, item in items.items() if "Circular" in path},
                         {self.notice_path: "imported", "/2026/Circular/80th.pdf": "failed"})
        # Curricula wait for a person to confirm the programme.
        self.assertEqual(items[self.course_path]["state"], "discovered")
        document = items[self.notice_path]["document_id"]
        await self.process(document)
        queue = (await self.call("GET", "/admin/notices?limit=100", self.platform))["items"]
        notice = next(n for n in queue if n["document_id"] == document)
        self.assertEqual((notice["title"], notice["issue_date"]), ("Elective Change (Sem 4)", "2026-11-20"))
        await self.call("GET", f"/notices/{notice['id']}", {}, 404)
        await self.call("POST", f"/admin/notices/{notice['id']}/verify", self.platform, json={
            "action": "approve", "verified_action_ids": [notice["actions"][0]["id"]]})
        shown = await self.call("GET", f"/notices/{notice['id']}", {})
        self.assertEqual(shown["notice"]["source"]["url"], f"https://{HOST}{self.notice_path}")

        again = await self.sync()
        self.assertEqual((again["unchanged"], again.get("imported", 0)), (1, 0))
        self.site.pages[self.notice_path] = pdf("Elective change, corrected", "Submit the form by 9 January 2099.", self.tag)
        self.assertEqual((await self.sync())["imported"], 1)
        corrected = (await self.items())[self.notice_path]["document_id"]
        self.assertNotEqual(corrected, document)
        await self.process(corrected)
        # The earlier version stays published until an administrator reviews the correction.
        queue = (await self.call("GET", "/admin/notices?limit=100", self.platform))["items"]
        newer = next(n for n in queue if n["document_id"] == corrected)
        self.assertIn(notice["id"], [c["id"] for c in newer["possible_conflicts"]])

    async def test_chosen_curriculum_is_public_after_import(self):
        await self.sync()
        item = (await self.items(doc_type="curriculum"))[self.course_path]
        self.assertEqual((item["department_code"], item["regulation_year"]), ("CSE", "2023"))
        path = f"/admin/sources/items/{item['id']}/import"
        await self.call("POST", path, self.platform, 422, json={})
        await self.call("POST", path, self.platform, 202, json={"department_code": self.dept, "regulation_year": "2023"})
        self.assertEqual(await sources._import(UUID(item["id"]), None), "imported")
        await self.process((await self.items())[self.course_path]["document_id"])
        answer = await self.call("POST", "/ask", {}, json={"query": f"How many credits is 23CSE101 in {self.dept} 2023?"})
        self.assertIn("carries 4 credits", answer["answer"])
        self.assertEqual(answer["citations"][0]["source_url"], f"https://{HOST}{self.course_path}")
        await self.call("POST", path, self.platform, 409, json={"department_code": self.dept, "regulation_year": "2023"})

    async def test_campus_page_and_timetable_reach_visitors_and_are_replaced(self):
        def grid(course):
            with pymupdf.open() as document:
                page = document.new_page(width=700, height=300)
                cells = [["Day", "8.50 am - 9.40 am", "9.40 am - 10.30 am", "10.45 am - 11.35 am", "2.05 pm - 2.55 pm"],
                         ["Monday", course, "", "Library", ""], ["Tuesday", "", "", "", course]]
                for r, row in enumerate(cells):
                    for c, cell in enumerate(row):
                        page.draw_rect((20 + c * 130, 20 + r * 40, 150 + c * 130, 60 + r * 40))
                        page.insert_text((24 + c * 130, 44 + r * 40), cell, fontsize=9)
                page.insert_text((20, 280), self.tag)
                return document.tobytes()
        code, path = self.dept, f"/TimeTable/PDF/2026_27/BTech/{self.dept}/BTech{self.dept}A2.pdf"
        self.site.pages.update({
            "/": HOME + '<a href="/resources/transport">Bus</a>',
            "/resources/transport": f'<title>Bus routes | S</title><div class="field--name-body"><p>Bus {self.tag} leaves at five. {"Ask the office. " * 20}</p></div>',
            "/TimeTable/": '<option value="2026_27" selected=\'selected\'><select name="drop_1"><option value="BTech"></select>',
            "/TimeTable/funcTimeTable.php": f'<option value="{code}">', path: grid("23CSE101")})
        with patch("app.connectors.intranet.date") as clock:
            clock.today.return_value, clock.side_effect = date(2026, 12, 25), date
            await self.sync()
            items = await self.items()
            for key in (path, "/resources/transport"):
                await self.process(items[key]["document_id"])
            bus = (await self.call("POST", "/search", {}, json={"query": self.tag, "module": "campus"}))["results"]
            self.assertEqual(bus[0]["document_name"], "Bus routes")
            self.assertIn({"department_code": code, "cohort": f"BTech {code} A", "semester": 2},
                          (await self.call("GET", "/timetable/classes", {}))["classes"])
            async def week():
                entries = (await self.call("GET", f"/timetable?department_code={code}", {}))["entries"]
                return [(e["weekday"], e["starts_at"], e["ends_at"], e["title"]) for e in entries]
            self.assertEqual(await week(), [(1, "08:50:00", "09:40:00", "23CSE101"), (1, "10:45:00", "11:35:00", "Library"),
                                            (2, "14:05:00", "14:55:00", "23CSE101")])
            async def ask(question):
                return await self.call("POST", "/ask", {}, json={"query": question})
            answer = await ask(f"for {code.lower()}a sem 2 monday which all classes there in timetable?")
            self.assertEqual([(row["starts_at"], row["title"]) for row in answer["schedule"]], [("08:50", "23CSE101"), ("10:45", "Library")])
            self.assertEqual((answer["mode"], answer["citations"][0]["document_id"]), ("timetable", items[path]["document_id"]))
            self.assertIn("No class is listed", (await ask(f"{code} A semester 2 classes on saturday"))["answer"])
            self.assertEqual(len((await ask(f"when is 23CSE101 class in {code} A timetable"))["schedule"]), 2)
            missing = await ask(f"{code} section A semester 7 timetable")
            self.assertTrue(missing["abstained"])
            self.assertEqual(missing["suggestions"], [f"BTech {code} A, semester 2 timetable"])
            self.site.pages[path] = grid("23CSE999")
            self.assertGreaterEqual((await self.sync())["imported"], 1)
            await self.process((await self.items())[path]["document_id"])
            self.assertEqual({title for *_, title in await week()}, {"23CSE999", "Library"})
        self.assertEqual((await self.call("GET", "/timetable", {}))["entries"], [])

    async def test_a_source_failure_is_reported_and_keeps_earlier_documents(self):
        await self.sync()
        self.site.pages["/"] = "<p>Redesigned</p>"
        self.assertEqual((await self.sync())["status"], "failed")
        source = (await self.call("GET", "/admin/sources", self.platform))["sources"][0]
        self.assertEqual(source["status"], "failed")
        self.assertIn("pages have changed", source["last_error"])
        self.assertEqual((await self.items())[self.notice_path]["state"], "imported")

    async def test_schedule_runs_only_enabled_and_due_sources(self):
        with patch.object(sources, "enqueue") as enqueue:
            await self.execute("INSERT INTO sources(key) VALUES('amrita_intranet') ON CONFLICT(key) DO UPDATE SET enabled=false,status='idle'")
            self.assertEqual(await sources.enqueue_due_syncs(), 0)
            await self.call("PATCH", "/admin/sources/amrita_intranet", self.platform, json={"enabled": True, "interval_hours": 6})
            await self.execute("UPDATE sources SET last_started_at=now()-interval '7 hours'")
            self.assertEqual(await sources.enqueue_due_syncs(), 1)
            self.assertEqual(await sources.enqueue_due_syncs(), 0)
            enqueue.assert_called_once_with("sync_source", "amrita_intranet")


class VisitorAccessTests(WorkflowTestCase):
    """People without an account see only what was published to everyone."""
    EVERYONE = ["public", "student", "faculty", "department_admin", "platform_admin"]

    async def test_visitors_see_published_documents_and_nothing_else(self):
        word = f"zebra{uuid4().hex[:8]}"
        text = f"SEMESTER III\n19CSE201 {word} Programming 2 0 3 3\nUnit 1 Basics\nThe {word} topic."
        private, _ = await self.upload(self.dept_admin, "private.txt", "curriculum", text, regulation_year="2019")
        open_to_students, _ = await self.upload(self.platform, "students.txt", "curriculum", text, department_code=self.dept, regulation_year="2019")
        # "All departments" still means signed-in readers.
        await self.call("GET", f"/documents/{open_to_students}/file", self.student)
        for document in (private, open_to_students):
            await self.call("GET", f"/documents/{document}/file", {}, 404)
        self.assertEqual((await self.call("GET", f"/curriculum/courses?q={word}", {}))["total"], 0)
        self.assertEqual((await self.call("POST", "/search", {}, json={"query": word}))["results"], [])
        hidden = await self.call("POST", "/ask", {}, json={"query": f"credits of {word} Programming"})
        self.assertEqual((hidden["abstained"], hidden["citations"]), (True, []))
        self.assertNotIn(self.dept, [p["department_code"] for p in (await self.call("GET", "/curriculum/programmes", {}))["programmes"]])

        published, _ = await self.upload(self.platform, "public.txt", "curriculum", text, department_code=self.dept,
                                         regulation_year="2019", permitted_roles=self.EVERYONE)
        await self.call("GET", f"/documents/{published}/file", {})
        self.assertEqual({c["document_id"] for c in (await self.call("GET", f"/curriculum/courses?q={word}", {}))["courses"]}, {published})
        self.assertEqual({r["document_id"] for r in (await self.call("POST", "/search", {}, json={"query": word}))["results"]}, {published})
        # A student of another department can read it too, as any visitor can.
        self.assertEqual((await self.call("GET", f"/curriculum/courses?q={word}", self.outsider))["total"], 1)

    async def test_visitors_cannot_reach_private_routes_or_use_bad_tokens(self):
        for path in ("/admin/documents", "/admin/notices", "/admin/sources", "/admin/users", "/auth/me"):
            await self.call("GET", path, {}, 401)
        await self.call("POST", "/ask", {"Authorization": "Bearer broken"}, 401, json={"query": "x"})
        await self.call("POST", "/admin/documents", self.dept_admin, 403, files={"file": ("a.txt", b"text")},
                        data={"doc_type": "other", "metadata": '{"permitted_roles":["public","student"]}'})

    async def test_notice_audience_still_limits_a_published_document(self):
        document, _ = await self.upload(self.platform, "n.txt", "notice", "Staff meeting\nAttend the meeting", permitted_roles=self.EVERYONE)
        notice = next(n for n in (await self.call("GET", "/admin/notices?limit=100", self.platform))["items"] if n["document_id"] == document)
        await self.call("POST", f"/admin/notices/{notice['id']}/verify", self.platform,
                        json={"action": "approve", "corrections": {"audience_scope": {"roles": ["faculty"]}}})
        await self.call("GET", f"/notices/{notice['id']}", {}, 404)
        await self.call("GET", f"/documents/{document}/file", {}, 404)

    @unittest.skipUnless(os.getenv("TEST_REDIS_URL"), "TEST_REDIS_URL is not configured")
    async def test_visitor_questions_are_limited(self):
        from app.core.config import get_settings
        with patch.object(get_settings(), "visitor_questions_per_minute", 0):
            await self.call("POST", "/ask", {}, 429, json={"query": "hello"})
            await self.call("POST", "/ask", self.student, json={"query": "hello"})


if __name__ == "__main__":
    unittest.main()
