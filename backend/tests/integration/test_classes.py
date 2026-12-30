"""Class updates: who may post, who sees them, and what the chat makes of them."""

from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, update

from app.models import AuditLog, ClassUpdate, CurriculumChunk, CurriculumCourse, Document, ExamEntry, StudyTopic, User
from app.services import class_service

FACULTY, REP, STUDENT = "faculty.cse@amrita.edu", "rep.cseb@amrita.edu", "student.cseb@amrita.edu"
OTHER_BATCH, ECE, DEPT, ADMIN = (
    "student.cse@amrita.edu", "student.ece@amrita.edu", "deptadmin.cse@amrita.edu", "admin@amrita.edu",
)  # fmt: skip
TODAY = date(2026, 12, 28)  # A Monday.
EVAL = {
    "department_code": "CSE", "batch_year": 2025, "section": "B", "kind": "evaluation", "title": "Lab evaluation 2",
    "course": "daa", "topics": "backtracking + dynamic programming", "due_date": "2027-01-02", "due_time": "14:00",
}  # fmt: skip


async def add_document(db, doc_type, title):
    key = uuid4()
    db.add(Document(
        id=key, filename=f"{title}.pdf", title=title, storage_path=f"x/{key}", mime_type="application/pdf",
        sha256_hash=key.hex * 2, doc_type=doc_type, source_origin="cli_seed", file_size_bytes=1, status="indexed",
    ))  # fmt: skip
    await db.flush()
    return key


@pytest.fixture(autouse=True)
async def curriculum(db, monkeypatch):
    monkeypatch.setattr(class_service, "calendar_today", lambda: TODAY)

    await db.execute(delete(StudyTopic))
    await db.execute(delete(ClassUpdate))
    document = await add_document(db, "curriculum", "CSE curriculum for classes")
    for code, name in (("23CSE211", "Design and Analysis of Algorithms"), ("23CSE214", "Operating Systems")):
        db.add(CurriculumCourse(
            document_id=document, department_code="CSE", regulation_year="2023", course_code=code, course_name=name,
            semester=4, credits=4,
        ))  # fmt: skip
    await db.commit()
    yield document
    await db.rollback()
    await db.execute(delete(ClassUpdate))
    await db.execute(delete(Document).where(Document.id == document))
    await db.execute(update(User).where(User.email == OTHER_BATCH).values(section=None, is_class_rep=False))
    await db.commit()


@pytest.fixture
def as_user(client, sign_in):
    async def call(who_asks, method, path, /, **body):
        who = await sign_in(who_asks)
        return await client.request(method, f"/classes{path}", headers=who["headers"], json=body or None)

    return call


async def test_one_line_is_read_and_nothing_is_stored(as_user, db):
    line = "jan 7th cseb lab eval 2 daa topic:backtrackin+dp"
    draft = (await as_user(FACULTY, "POST", "/updates/read", text=line)).json()
    assert (draft["title"], draft["kind"], draft["due_date"]) == ("Lab evaluation 2", "evaluation", "2027-01-07")
    assert (draft["department_code"], draft["section"], draft["batch_year"]) == ("CSE", "B", 2025)
    assert (draft["course"], draft["topics"]) == ("23CSE211 Design and Analysis of Algorithms", "backtrackin+dp")
    draft = (await as_user(REP, "POST", "/updates/read", text="os quiz 1 tomorrow 10:30 room C203")).json()
    assert (draft["title"], draft["due_date"], draft["due_time"]) == ("Quiz 1", "2026-12-29", "10:30:00")
    assert (draft["course"], draft["venue"]) == ("23CSE214 Operating Systems", "C203")
    assert (draft["department_code"], draft["batch_year"], draft["section"]) == ("CSE", 2025, "B")
    assert (await db.scalars(select(ClassUpdate))).all() == []


async def test_only_the_class_sees_it(as_user, db):
    posted = await as_user(FACULTY, "POST", "/updates", **EVAL)
    assert posted.status_code == 201, posted.text
    assert posted.json()["course_name"] == "Design and Analysis of Algorithms"
    seen = {}
    for email in (STUDENT, REP, FACULTY, DEPT, ADMIN, OTHER_BATCH, ECE):
        seen[email] = len((await as_user(email, "GET", "/updates")).json()["items"])
    assert seen == {STUDENT: 1, REP: 1, FACULTY: 1, DEPT: 1, ADMIN: 1, OTHER_BATCH: 0, ECE: 0}
    # The same batch in another section, and one that has not chosen a section.
    for section, count in (("A", 0), (None, 0), ("B", 1)):
        await db.execute(update(User).where(User.email == STUDENT).values(section=section))
        await db.commit()
        page = (await as_user(STUDENT, "GET", "/updates")).json()
        assert (len(page["items"]), page["needs_section"]) == (count, section is None)
    row = await db.scalar(select(AuditLog).where(AuditLog.action == "class_update.posted").limit(1))
    assert row.context["to"].startswith("CSE B")


async def test_who_may_post(as_user):
    assert (await as_user(STUDENT, "POST", "/updates", **EVAL)).status_code == 403
    # Reading a line stores nothing, and students use it for a test of their own.
    assert (await as_user(STUDENT, "POST", "/updates/read", text="quiz tomorrow")).status_code == 200
    assert (await as_user(REP, "POST", "/updates", **EVAL)).status_code == 201
    again = await as_user(FACULTY, "POST", "/updates", **EVAL)
    assert again.status_code == 409 and "CSE B Representative" in again.json()["message"]
    for change in ({"section": "A"}, {"section": None}, {"batch_year": 2024}, {"department_code": "ECE"}):
        assert (await as_user(REP, "POST", "/updates", **{**EVAL, **change})).status_code == 403
    assert (await as_user(DEPT, "POST", "/updates", **{**EVAL, "department_code": "ECE"})).status_code == 403
    assert (await as_user(FACULTY, "POST", "/updates", **{**EVAL, "department_code": "ECE"})).status_code == 201
    assert (await as_user(FACULTY, "POST", "/updates", **{**EVAL, "due_date": "2026-12-01"})).status_code == 422


async def test_changing_and_taking_back(as_user):
    made = (await as_user(FACULTY, "POST", "/updates", **EVAL)).json()
    path = f"/updates/{made['id']}"
    for email in (STUDENT, REP, ECE):  # A representative can't change what a teacher wrote.
        assert (await as_user(email, "PUT", path, **EVAL)).status_code in (403, 404)
        assert (await as_user(email, "DELETE", path)).status_code == 404
    changed = await as_user(FACULTY, "PUT", path, **{**EVAL, "due_date": "2027-01-04"})
    assert changed.status_code == 200 and changed.json()["due_date"] == "2027-01-04"
    assert (await as_user(DEPT, "DELETE", path)).status_code == 204
    assert (await as_user(STUDENT, "GET", "/updates")).json()["items"] == []


async def test_representatives_are_chosen_by_their_department(as_user, client, sign_in):
    for email in (STUDENT, REP):
        assert (await as_user(email, "GET", "/representatives")).status_code == 403
        assert (await as_user(email, "POST", "/representatives", email=STUDENT, section="A")).status_code == 403
    assert (await as_user(FACULTY, "POST", "/representatives", email=ECE, section="A")).status_code == 404
    made = await as_user(FACULTY, "POST", "/representatives", email=OTHER_BATCH, section="A")
    assert made.status_code == 201 and OTHER_BATCH in {item["email"] for item in made.json()["items"]}
    # The section of a representative is fixed, or they could post to any class.
    headers = (await sign_in(OTHER_BATCH))["headers"]
    assert (await client.put("/auth/section", headers=headers, json={"section": "B"})).status_code == 409
    who = next(item["id"] for item in made.json()["items"] if item["email"] == OTHER_BATCH)
    assert (await as_user(FACULTY, "DELETE", f"/representatives/{who}")).status_code == 204
    chosen = await client.put("/auth/section", headers=headers, json={"section": "B"})
    assert chosen.json()["user"]["section"] == "B"
    refused = {**EVAL, "batch_year": 2024}
    assert (await as_user(OTHER_BATCH, "POST", "/updates", **refused)).status_code == 403


async def ask(db, email, message, previous=None, today=TODAY):
    user = class_service.CurrentUser.model_validate(await db.scalar(select(User).where(User.email == email)))
    return await class_service.asked_about(db, user, message, previous, today)


async def test_the_chat_lists_plans_and_practises(as_user, db):
    await as_user(FACULTY, "POST", "/updates", **EVAL)
    await as_user(REP, "POST", "/updates", **{**EVAL, "course": "os", "title": "Quiz 1", "topics": "deadlocks", "due_date": "2027-01-01", "due_time": None})  # fmt: skip
    found = await ask(db, STUDENT, "which all evaluation will be there this week")
    assert "Friday, 1 January 2027" in found.direct and "backtracking + dynamic programming" in found.direct
    assert found.direct.index("Operating Systems") < found.direct.index("Design and Analysis")
    assert len(found.evidence) == 2 and found.evidence[0].live
    assert "Operating" not in (await ask(db, STUDENT, "when is the daa lab eval")).direct

    plan = await ask(db, STUDENT, "make a study plan for it", found.noted)
    assert "study backtracking" in plan.direct and "study deadlocks" in plan.direct and "Today" in plan.direct
    assert "Sunday, 3 January" not in plan.direct
    papers = await ask(db, STUDENT, "past questions on these topics", found.noted)
    assert papers.missing and papers.final  # No papers are stored yet.

    assert (await ask(db, OTHER_BATCH, "any evaluation this week")).missing
    assert "own class" in (await ask(db, STUDENT, "any evaluation for ece a this week")).missing
    for other in (
        "what is the evaluation pattern of daa",
        "when is the last date for project submission",
        "library timing",
    ):
        assert await ask(db, STUDENT, other) is None or "submission" in other


@pytest.fixture
async def units(db, curriculum):
    course = await db.scalar(select(CurriculumCourse.id).where(CurriculumCourse.course_code == "23CSE211"))
    for number, topics in ((2, "Greedy Algorithm - Dynamic Programming: 0-1 Knapsack problem"), (3, "Backtracking")):
        db.add(CurriculumChunk(
            document_id=curriculum, course_id=course, chunk_type="syllabus_unit", page_number=4,
            content=f"23CSE211 Design and Analysis of Algorithms\nUnit {number}: {topics}",
            metadata_json={"unit_number": number, "order": number}, embedding=[1.0] + [0.0] * 767,
        ))  # fmt: skip
    await db.commit()


async def test_the_plan_follows_what_was_finished(as_user, db, units):
    three = "backtracking, dynamic programming, greedy"
    made = (await as_user(FACULTY, "POST", "/updates", **{**EVAL, "topics": three})).json()
    plan = await ask(db, STUDENT, "make a study plan for this week")
    assert "study backtracking (syllabus unit 3" in plan.direct and "0-1 Knapsack problem" in plan.direct
    assert plan.computed and any("Unit 2" in item.content for item in plan.evidence)

    heard = await ask(db, STUDENT, "i finished backtracking but not greedy", plan.noted)
    assert "Noted as finished: backtracking. Still to do: greedy." in heard.direct
    assert "finished 1 of 3" in heard.direct and "study backtracking" not in heard.direct

    # Two days later in a new chat: what was missed starts again today.
    later = await ask(db, STUDENT, "what should i study today", today=TODAY + timedelta(2))
    assert "Planned for an earlier day and not marked as finished: dynamic programming" in later.direct
    assert "study dynamic programming" in later.direct and "study backtracking" not in later.direct
    left = await ask(db, STUDENT, "what is left", later.noted, TODAY + timedelta(2))
    assert "Finished: backtracking" in left.direct and "Left: dynamic programming, greedy" in left.direct

    undone = await ask(db, STUDENT, "actually i didn't finish backtracking", left.noted, TODAY + timedelta(2))
    assert "Still to do: backtracking" in undone.direct and "study backtracking" in undone.direct
    assert await ask(db, STUDENT, "i finished my hostel form") is None

    # Everybody has their own progress, and the page shows the same as the chat.
    await db.commit()  # As the chat does after each answer. The page would wait for it otherwise.
    path = f"/updates/{made['id']}/topics"
    ticked = await as_user(STUDENT, "PUT", path, topic="greedy", done=True)
    assert [item["done"] for item in ticked.json()["study"]] == [False, False, True]
    for email, done in ((STUDENT, [False, False, True]), (REP, [False, False, False])):
        page = (await as_user(email, "GET", "/updates")).json()["items"]
        assert [item["done"] for item in page[0]["study"]] == done
    assert (await as_user(FACULTY, "GET", "/updates")).json()["items"][0]["study"] == []
    assert (await as_user(STUDENT, "PUT", path, topic="graphs", done=True)).status_code == 404
    for email in (ECE, OTHER_BATCH, FACULTY):
        assert (await as_user(email, "PUT", path, topic="greedy", done=True)).status_code == 404
    owners = set(await db.scalars(select(StudyTopic.user_id).where(StudyTopic.done_on.is_not(None))))
    assert owners == {await db.scalar(select(User.id).where(User.email == STUDENT))}


async def test_what_is_over(as_user, db):
    await as_user(FACULTY, "POST", "/updates", **{**EVAL, "due_date": str(TODAY)})
    await as_user(REP, "POST", "/updates", **{**EVAL, "course": "os", "title": "Quiz 1", "topics": "paging"})
    after, tuesday = TODAY + timedelta(8), TODAY + timedelta(1)
    both = await ask(db, STUDENT, "which tests are over", today=after)
    assert "These are over for your class" in both.direct and "Quiz 1" in both.direct and "Lab eval" in both.direct
    assert "Quiz 1" not in (await ask(db, STUDENT, "was there any test yesterday", today=tuesday)).direct
    still = await ask(db, STUDENT, "is os quiz over", today=tuesday)
    assert still.direct.startswith("No, that is still ahead.") and "Quiz 1" in still.direct
    assert (await ask(db, STUDENT, "did we have a test last week", today=tuesday)).missing


async def test_a_question_goes_through_the_chat(as_user, client, sign_in, monkeypatch, db):
    soon = class_service.datetime.now(class_service.INDIA).date() + timedelta(2)
    monkeypatch.setattr(class_service, "calendar_today", lambda: soon - timedelta(2))
    await as_user(FACULTY, "POST", "/updates", **{**EVAL, "due_date": str(soon)})
    headers = (await sign_in(STUDENT))["headers"]
    first = (await client.post("/chat", headers=headers, json={"message": "what evaluations are coming up"})).json()
    assert not first["abstained"] and "Lab evaluation 2" in first["answer"] and first["suggestions"]
    assert first["citations"][0]["source_url"] == "/class"
    follow = {"message": first["suggestions"][0], "conversation_id": first["conversation_id"]}
    second = (await client.post("/chat", headers=headers, json=follow)).json()
    assert "**Your plan**" in second["answer"], second


async def test_official_exams_are_part_of_the_week(db):
    document = await add_document(db, "campus", "Midterm schedule for classes")
    db.add(ExamEntry(
        document_id=document, degree="B.Tech", batch_year=2025, exam_type="midterm", academic_year="2026-27",
        exam_date=date(2026, 12, 30), session="", programmes=["CSE"], course="23MAT216 Probability", page_number=1,
    ))  # fmt: skip
    await db.commit()
    try:
        found = await ask(db, STUDENT, "any tests this week")
        assert "exam, 23MAT216 Probability" in found.direct
    finally:
        await db.execute(delete(Document).where(Document.id == document))
        await db.commit()


async def test_teachers_add_papers_and_follow_only_their_own(client, sign_in, db):
    headers = (await sign_in(FACULTY))["headers"]
    line = b"A question paper of a teacher that nobody has read yet, with some more words in it."
    sent = {"files": {"file": ("paper.txt", line, "text/plain")}, "headers": headers}
    refused = await client.post("/admin/documents/upload", **sent, data={"doc_type": "campus"})
    assert refused.status_code == 403
    made = await client.post(
        "/admin/documents/upload", **sent, data={"doc_type": "pyq", "permitted_departments": "ECE"}
    )
    assert made.status_code == 202, made.text
    document = await db.get(Document, UUID(made.json()["document_id"]))
    assert document.permitted_departments == ["CSE"]
    listed = (await client.get("/admin/documents", headers=headers)).json()
    assert {item["id"] for item in listed["items"]} == {str(document.id)}
    assert (await client.get("/admin/notices/pending", headers=headers)).status_code == 403
    await db.execute(delete(Document).where(Document.id == document.id))
    await db.commit()
