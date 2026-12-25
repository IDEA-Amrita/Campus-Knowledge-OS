"""Questions about one teacher's hours, over the timetables of all sections."""

from datetime import time

import pytest
from sqlalchemy import select, update

from app.models import Document, TimetableEntry
from app.services.teacher_service import people_in
from tests.integration.test_answers import (  # noqa: F401 - the fixtures are used by name
    CSE,
    ECE,
    SLOTS,
    ask,
    llm,
    models,
    no_documents,
)


@pytest.fixture(autouse=True)
async def week(db, no_documents):
    """Two sections, whose sheets write the same teacher in two ways."""
    lessons = {
        "A": [(5, "10:45", "11:35", "Algorithms", "Dr.Ramraj T", None), (1, "08:50", "09:40", "Networks", "Dr. Aarthi N", None)],
        "B": [(1, "10:45", "11:35", "Algorithms", "Dr. T. Ramraj", None), (1, "08:50", "09:40", "Graphs", "Dr. Aarthi R", None),
              (2, "08:50", "09:40", "Systems (Lab)", "Dr. Karthi R.", "Dr.T. Ramraj; Ms. Bindu KR (Ph.D Scholar)")],
    }  # fmt: skip
    for section, rows in lessons.items():
        document = Document(
            filename=f"{section}.pdf", title=f"CSE {section}", doc_type="campus", status="indexed", storage_path=section,
            sha256_hash=section * 64, mime_type="application/pdf", metadata_json={"category": "timetables", "extraction": {"slots": SLOTS}},
        )  # fmt: skip
        db.add(document)
        await db.flush()
        for day, starts, ends, title, faculty, helpers in rows:
            db.add(TimetableEntry(
                document_id=document.id, degree="BTech", department_code="CSE", section=section, semester=4, weekday=day,
                starts_at=time.fromisoformat(starts), ends_at=time.fromisoformat(ends), title=title, faculty=faculty, helpers=helpers,
            ))  # fmt: skip
    await db.commit()
    assert (await db.scalars(select(TimetableEntry.id))).all()


def test_names():
    assert people_in("Dr.Ramraj T")[0][1:] == people_in("Dr. T. Ramraj")[0][1:]
    assert [name for name, *_ in people_in("Dr. R Karthi Ms. Bhavana Kotagiri")] == [
        "Dr. R Karthi",
        "Ms. Bhavana Kotagiri",
    ]
    assert people_in("CIR Faculty") == people_in(None) == []


async def test_a_teacher_is_followed_through_every_section(client, sign_in, llm):
    llm.plan = None  # No language model is asked.
    student, talk = await sign_in(CSE), None

    async def say(message):
        nonlocal talk
        reply = await ask(client, student, message, talk)
        talk = reply["conversation_id"]
        return reply["answer"] or reply["abstention_reason"]

    first = await say("is ramraj t available at friday slot 4?")
    assert "has a class on Friday in slot 4 (10:45 to 11:35)" in first and "CSE A sem 4" in first
    again = await say("i mean is he has any class ?were not talkin about cse g")
    assert "on Friday in slot 4" in again and "Ramraj" in again
    assert "has no class on Monday in slot 5" in await say("and on monday slot 5?")
    free = await say("when is he free on monday")
    assert "11:35 to 13:15 (slots 5 and 6)" in free and "CSE B sem 4" in free
    whole = await say("ramraaj timetable")
    assert "(assists)" in whole and whole.count("Algorithms") == 2
    assert "no classes on Wednesday" in await say("does ramraj have class on wednesday")


async def test_two_teachers_with_one_name(client, sign_in, llm):
    llm.plan = None
    student = await sign_in(CSE)
    reply = await ask(client, student, "aarthi free hours on monday")
    assert "Which teacher" in reply["answer"] and len(reply["suggestions"]) == 2
    assert "Graphs" in (await ask(client, student, reply["suggestions"][1]))["answer"]


async def test_other_questions_are_left_alone(client, sign_in, llm):
    llm.plan = {"question": "q", "reply": "Which class do you mean?"}
    student = await sign_in(CSE)
    for message in ("who is taking algorithms", "where is the library", "graphs class on monday"):
        assert "Ramraj" not in ((await ask(client, student, message))["answer"] or "")


async def test_the_timetable_page(client, sign_in, db):
    student, other = await sign_in(CSE), await sign_in(ECE)
    choices = (await client.get("/timetables/choices", headers=student["headers"])).json()
    assert [item["section"] for item in choices["classes"]] == ["A", "B"] and len(choices["teachers"]) == 5
    wanted = {"degree": "BTech", "programme": "CSE", "semester": 4, "section": "B"}
    week = (await client.get("/timetables/class", params=wanted, headers=student["headers"])).json()
    assert [lesson["title"] for lesson in week["lessons"]] == ["Graphs", "Algorithms", "Systems (Lab)"]
    assert len(week["slots"]) == len(SLOTS) and week["document_id"]
    teacher = {"name": next(name for name in choices["teachers"] if "Ramraj" in name)}
    theirs = (await client.get("/timetables/teacher", params=teacher, headers=student["headers"])).json()
    assert [(lesson["who"], lesson["assists"]) for lesson in theirs["lessons"]] == [
        ("CSE B, sem 4", False), ("CSE B, sem 4", True), ("CSE A, sem 4", False),
    ]  # fmt: skip
    # Another department sees nothing of sheets that are limited to CSE.
    await db.execute(update(Document).values(permitted_departments=["CSE"]))
    await db.commit()
    assert (await client.get("/timetables/choices", headers=other["headers"])).json()["teachers"] == []
    for path, params in (("class", wanted), ("teacher", teacher)):
        assert (await client.get(f"/timetables/{path}", params=params, headers=other["headers"])).status_code == 404
