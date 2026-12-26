"""The regular check of the campus intranet. The site is replaced, so no test calls it."""

import hashlib
from datetime import date

import httpx
import pytest
from sqlalchemy import select

from app.connectors import intranet
from app.connectors.base import PoliteClient
from app.core.config import get_settings
from app.models import CurriculumCourse, Document, Notice
from app.services import document_service, sync_service
from tests.integration.test_answers import ADMIN, CSE, pdf

TODAY = date(2026, 12, 26)
BODY = '<title>{} | Site</title><div class="field--name-body">{}</div>'
COURSES = [f"SEMESTER I\n23XYZ10{number} Subject {name} 3-0-2 4 70:30" for number, name in enumerate(("One", "Two"), 1)]


def words(text):
    return "<p>" + f"{text} " * 20 + "</p>"


@pytest.fixture
def pages():
    """Every test has its own addresses and words, because a file is stored once."""
    return {
        "/": '<a href="/resources/bus">Bus</a><a href="/circulars/2026">C</a><a href="/academics/undergraduate">UG</a>',
        "/resources/bus": BODY.format("Bus routes", words("The bus leaves at five.")),
        "/circulars/2026": '<li>20-11-2026 <a href="/2026/Circular/Fee.pdf">Fee payment</a></li>',
        "/2026/Circular/Fee.pdf": pdf(["Circular\nPay the fee by 5 January 2027."]),
        "/academics/undergraduate": BODY.format("Undergraduate", ""),
    }


@pytest.fixture
async def check(pages, monkeypatch, db):
    """Runs one check, reads what it queued, and returns the report with the requests it made."""
    await db.execute(Document.__table__.update().values(source_url=None))
    await db.commit()
    queued = []

    async def enqueue(document_id):
        queued.append(document_id)

    monkeypatch.setattr(sync_service, "enqueue", enqueue)
    asked = []

    def reply(request):
        asked.append(request)
        value = pages.get(request.url.path, 404)
        if isinstance(value, int):
            return httpx.Response(value)
        content = value if isinstance(value, bytes) else value.encode()
        etag = f'"{hashlib.sha256(content).hexdigest()}"'
        if request.headers.get("if-none-match") == etag:
            return httpx.Response(304)
        return httpx.Response(200, content=content, headers={"etag": etag})

    async def run():
        queued.clear()
        asked.clear()
        client = PoliteClient(intranet.HOST, max_bytes=1_000_000, transport=httpx.MockTransport(reply), interval=0)
        report = await sync_service.run(client, TODAY)
        report.read = [await document_service.ingest(document_id) for document_id in queued]
        report.asked = asked
        return report

    return run


async def versions(db, path):
    db.expire_all()
    rows = await db.scalars(
        select(Document)
        .where(Document.source_url == f"https://{intranet.HOST}{path}")
        .order_by(Document.created_at, Document.id)
    )
    return list(rows)


async def test_new_changed_and_unchanged(check, pages, db):
    first = await check()
    assert (first.state, first.added, first.changed, first.failed) == ("done", 2, 0, [])
    (bus,) = await versions(db, "/resources/bus")
    assert (bus.title, bus.status, bus.source_origin) == ("Bus routes", "indexed", "intranet")
    (circular,) = await versions(db, "/2026/Circular/Fee.pdf")
    notice = await db.scalar(select(Notice).where(Notice.document_id == circular.id))
    # The college checked it before publishing it. The dates that were read still say that nobody confirmed them.
    assert (notice.status, notice.admin_verified) == ("active", False)

    second = await check()
    assert (second.added, second.changed, second.read) == (0, 0, [])

    pages["/resources/bus"] = BODY.format("Bus routes", words("The bus leaves at six."))
    third = await check()
    assert (third.added, third.changed, third.read) == (0, 1, ["indexed"])
    old, new = await versions(db, "/resources/bus")
    assert (old.status, new.status) == ("discarded", "indexed")
    assert "replaces" not in new.metadata_json

    pages["/resources/bus"] = BODY.format("Bus routes", words("The bus leaves at five."))
    assert (await check()).read == ["indexed"]  # Back to the first version.
    old, new = await versions(db, "/resources/bus")
    assert (old.status, new.status) == ("indexed", "discarded")


async def test_a_changed_circular_replaces_the_one_at_the_same_address(check, pages, db):
    pages["/2026/Circular/Fee.pdf"] = pdf(["Circular two\nPay the fee by 6 January 2027."])
    await check()
    (approved,) = await versions(db, "/2026/Circular/Fee.pdf")
    notice = await db.scalar(select(Notice).where(Notice.document_id == approved.id))
    assert notice.status == "active"
    pages["/2026/Circular/Fee.pdf"] = pdf(["Circular two\nPay the fee by 9 January 2027."])
    await check()
    old, new = await versions(db, "/2026/Circular/Fee.pdf")
    assert old.status == new.status == "indexed"
    states = await db.execute(select(Notice.document_id, Notice.status).where(Notice.document_id.in_([old.id, new.id])))
    assert dict(states.all()) == {old.id: "superseded", new.id: "active"}


async def test_a_page_is_hidden_only_after_it_was_missing_three_times(check, pages, db):
    pages["/resources/bus"] = BODY.format("Bus routes", words("The bus leaves at seven."))
    await check()
    pages["/resources/bus"] = 404
    pages["/2026/Circular/Fee.pdf"] = 404
    assert [(await check()).removed for _ in range(3)] == [0, 0, 1]
    assert [item.status for item in await versions(db, "/resources/bus")] == ["discarded"]
    # A circular is never hidden by the check.
    assert [item.status for item in await versions(db, "/2026/Circular/Fee.pdf")] == ["indexed"]


async def test_a_page_prepared_by_hand_is_never_replaced(check, pages, db):
    address = f"https://{intranet.HOST}/library-committee"
    held = {"filename": "c.txt", "storage_path": "c.txt", "sha256_hash": "c" * 64, "doc_type": "campus"}
    db.add(Document(**held, title="Library committee", status="indexed", source_url=address))
    await db.commit()
    pages["/library-committee"] = "<script>one</script><p>Chair: A</p>"
    first = await check()
    assert (first.changed, first.waiting) == (0, [])
    pages["/library-committee"] = "<script>two</script><p>Chair:  A</p>"
    assert (await check()).waiting == []  # Only the text counts.
    pages["/library-committee"] = "<p>Chair: B</p>"
    assert (await check()).waiting == ["Library committee: the page changed, and our copy was prepared by hand"]
    assert [item.status for item in await versions(db, "/library-committee")] == ["indexed"]


async def test_the_foot_of_the_site_is_left_out():
    page = BODY.format("Bus", "<p>Buses leave at five.</p><p>Follow us</p><p>on social media</p><p>facebook</p>")
    text = intranet.IntranetConnector.page_text(page)
    assert text == "Buses leave at five."


async def test_a_broken_site_changes_nothing(check, pages, db):
    pages["/resources/bus"] = BODY.format("Bus routes", words("The bus leaves at eight."))
    await check()
    pages["/"] = 503
    report = await check()
    assert report.state == "failed" and "503" in report.problem
    assert [item.status for item in await versions(db, "/resources/bus")] == ["indexed"]


async def test_a_curriculum_is_replaced_only_by_a_full_one(check, pages, db):
    path = "/2026/Syllabus/XYZ-2023.pdf"
    listing = f'<ul><li><a href="{path}">B.TECH. AUTOMATION AND ROBOTICS 2023</a></li>'
    listing += '<li><a href="/2026/Syllabus/New.pdf">New Electives</a></li></ul>'
    pages["/academics/undergraduate"] = BODY.format("Undergraduate", listing)
    pages[path] = pdf(COURSES)

    async def courses():
        rows = await db.execute(
            select(CurriculumCourse.course_code, Document.status)
            .join(Document)
            .where(CurriculumCourse.department_code == "ARE")
            .order_by(CurriculumCourse.course_code)
        )
        return rows.all()

    report = await check()
    assert "indexed" in report.read and [line.split(":")[0] for line in report.waiting] == ["New Electives"]
    assert await courses() == [("23XYZ101", "indexed"), ("23XYZ102", "indexed")]

    pages[path] = pdf(["Wrong file\nThis page holds no courses."])
    assert (await check()).read == ["failed"]
    assert len(await courses()) == 2  # The one in use stays.
    assert (await check()).read == []  # The wrong file isn't read again.

    pages[path] = pdf([*COURSES, "SEMESTER II\n23XYZ103 Subject Three 3-0-0 3 70:30"])
    assert (await check()).read == ["indexed"]
    assert await courses() == [(f"23XYZ10{number}", "indexed") for number in (1, 2, 3)]

    # "Try again" accepts a smaller version that a person looked at.
    pages[path] = pdf(["SEMESTER I\n23XYZ109 Subject Nine 3-0-0 3 70:30"])
    assert (await check()).read == ["failed"]
    doubted = (await versions(db, path))[-1]
    assert "far less" in doubted.error_message
    assert await document_service.ingest(doubted.id) == "indexed"
    assert await courses() == [("23XYZ109", "indexed")]


async def test_the_regular_time_and_the_button(client, sign_in, db, monkeypatch):
    runs = []

    async def run():
        runs.append(1)

    monkeypatch.setattr(sync_service, "run", run)
    await sync_service.sync_if_due({})
    assert not runs  # Turned off in the tests.
    monkeypatch.setattr(get_settings(), "intranet_sync_hours", 8)
    await sync_service.sync_if_due({})
    assert len(runs) == 1
    await sync_service._save(
        sync_service.Report(state="done", started=sync_service.datetime.now(sync_service.UTC).isoformat())
    )
    await sync_service.sync_if_due({})
    assert len(runs) == 1  # Not due yet.

    assert (await client.post("/admin/sync", headers=(await sign_in(CSE))["headers"])).status_code == 403
    admin = (await sign_in(ADMIN))["headers"]
    reply = await client.post("/admin/sync", headers=admin)
    assert reply.status_code == 202 and reply.json()["every_hours"] == 8
    await sync_service.sync_if_due({})
    assert len(runs) == 2
    assert (await client.get("/admin/sync", headers=admin)).json()["state"] == "done"


async def test_last_semesters_timetables_end_when_the_new_ones_are_out(db, monkeypatch):
    def listed(year, semester):
        address = f"https://{intranet.HOST}/TimeTable/PDF/{year}/A{semester}.pdf"
        details = {"academic_year": year.replace("_", "-")}
        return intranet.SourceItem(address, "Timetable", "campus", category="timetables", details=details)

    hidden = []

    async def hide(documents, _):
        hidden.extend(documents)
        return len(hidden)

    monkeypatch.setattr(sync_service, "_hide", hide)
    old = Document(metadata_json={"category": "timetables"})
    held = {listed("2026_27", 7).url: sync_service._Held(old)}
    assert await sync_service._retire_timetables(held, [], TODAY) == 0
    assert await sync_service._retire_timetables(held, [listed("2025_26", 8)], TODAY) == 0
    assert await sync_service._retire_timetables(held, [listed("2026_27", 8)], TODAY) == 1
    assert hidden == [old]
