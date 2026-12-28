"""The study page: what is ahead, the plan, and past questions with worked answers for each topic."""

from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, update

from app.ai.llm import LLMUnavailable
from app.models import AuditLog, Document, ExamEntry, PyqQuestion
from app.services import class_service, printed_question, pyq_service, solution_service
from tests.integration.test_answers import WordVectors, pdf
from tests.integration.test_classes import (  # noqa: F401 - the fixtures are used by name
    ADMIN,
    DEPT,
    ECE,
    EVAL,
    FACULTY,
    OTHER_BATCH,
    REP,
    STUDENT,
    TODAY,
    add_document,
    as_user,
    curriculum,
    units,
)
from tests.integration.test_papers import Reviewer, upload

PAPER = (
    "B.Tech End Semester Examination, December 2025\nFourth Semester\nComputer Science and Engineering\n"
    "23CSE211 Design and Analysis of Algorithms\n1. Explain backtracking for the n queens problem. [8]\n"
    "2. Explain backtracking for graph colouring. [6]\n3. Define a spanning tree. [2]"
)


@pytest.fixture(autouse=True)
def vectors(monkeypatch):
    monkeypatch.setattr(pyq_service, "get_embeddings", WordVectors)


@pytest.fixture
async def paper(client, sign_in, db):
    document = await upload(client, await sign_in(ADMIN), pdf([PAPER]))
    yield document
    await db.rollback()
    await db.execute(delete(Document).where(Document.id == document))
    await db.commit()


async def test_the_page_shows_what_is_ahead_and_plans_it(as_user, db, units):  # noqa: F811
    made = (await as_user(FACULTY, "POST", "/updates", **EVAL)).json()
    client_get = await board(as_user)
    [task] = client_get["tasks"]
    assert (task["key"], task["due"], task["at"]) == (made["id"], "2027-01-02", "14:00")
    assert task["private"] is False and task["update_id"] == made["id"]
    assert [part["name"] for part in task["parts"]] == ["backtracking", "dynamic programming"]
    steps = [(day["day"], step["part"]) for day in client_get["days"] for step in day["steps"]]
    assert steps[0] == (str(TODAY), "backtracking") and steps[-1] == ("2027-01-01", None)

    ticked = await study(as_user, STUDENT, "PUT", "/parts", task=made["id"], part="backtracking", done=True)
    after = ticked.json()
    assert after["tasks"][0]["parts"][0]["done"] is True
    assert "backtracking" not in [step["part"] for day in after["days"] for step in day["steps"]]
    again = await study(as_user, STUDENT, "PUT", "/parts", task=made["id"], part="backtracking", done=False)
    assert again.json()["tasks"][0]["parts"][0]["done"] is False

    # Another class has nothing to do with it, and its key opens nothing.
    assert (await study(as_user, ECE, "GET", "")).json()["tasks"] == []
    refused = await study(as_user, ECE, "PUT", "/parts", task=made["id"], part="backtracking", done=True)
    assert refused.status_code == 404
    unknown = await study(as_user, STUDENT, "PUT", "/parts", task=made["id"], part="graphs", done=True)
    assert unknown.status_code == 404
    assert (await study(as_user, FACULTY, "GET", "")).status_code == 403


async def test_what_was_missed_moves_to_today(as_user, monkeypatch):  # noqa: F811
    await as_user(FACULTY, "POST", "/updates", **EVAL)
    assert (await board(as_user))["moved"] == []
    monkeypatch.setattr(class_service, "calendar_today", lambda: TODAY + timedelta(1))
    later = await board(as_user)
    assert later["moved"] == ["backtracking"]
    assert later["days"][0]["steps"][0]["part"] == "backtracking"
    assert (await board(as_user))["moved"] == []


async def test_official_exams_are_on_the_page(as_user, db):  # noqa: F811
    key = await add_document(db, "campus", "Exams for the study page")
    db.add(ExamEntry(
        document_id=key, degree="B.Tech", exam_type="end_semester", academic_year="2026-27", batch_year=2025, programmes=["CSE"], exam_date=date(2027, 1, 5),
        session="FN", course="23CSE214 Operating Systems", page_number=1,
    ))  # fmt: skip
    await db.commit()
    [task] = (await board(as_user))["tasks"]
    assert (task["kind"], task["update_id"], task["due"]) == ("exam", None, "2027-01-05")
    await db.execute(delete(Document).where(Document.id == key))
    await db.commit()


async def test_a_student_adds_a_test_only_for_themselves(as_user, db):  # noqa: F811
    own = {**EVAL, "title": "Quiz 1", "private": True}
    # The class they claim doesn't count.
    made = await as_user(STUDENT, "POST", "/updates", **{**own, "department_code": "ECE", "section": "A"})
    assert made.status_code == 201, made.text
    item = made.json()
    assert (item["department_code"], item["section"], item["private"], item["can_edit"]) == ("CSE", "B", True, True)
    assert [task["private"] for task in (await board(as_user))["tasks"]] == [True]

    for email in (REP, FACULTY, DEPT, ADMIN, ECE, OTHER_BATCH):
        assert (await as_user(email, "GET", "/updates")).json()["items"] == [], email
        assert (await as_user(email, "PUT", f"/updates/{item['id']}", **EVAL)).status_code == 404, email
        assert (await as_user(email, "DELETE", f"/updates/{item['id']}")).status_code == 404, email
    entry = await db.scalar(
        select(AuditLog).where(AuditLog.action.like("class_update%")).order_by(AuditLog.created_at.desc()).limit(1)
    )
    assert (entry.action, entry.context) == ("class_update.posted", {"to": "only the student"})

    # The class can still be told of the same test, and nobody learns that a student had noted it.
    assert (await as_user(REP, "POST", "/updates", **{**EVAL, "title": "Quiz 1"})).status_code == 201
    twice = await as_user(STUDENT, "POST", "/updates", **own)
    assert twice.status_code == 409

    # Without "private" nothing has changed: only a representative posts to the class.
    assert (await as_user(STUDENT, "POST", "/updates", **EVAL)).status_code == 403
    assert (await as_user(FACULTY, "POST", "/updates", **{**EVAL, "private": True})).status_code == 422
    changed = await as_user(STUDENT, "PUT", f"/updates/{item['id']}", **{**EVAL, "title": "Quiz 3"})
    assert changed.status_code == 200 and changed.json()["private"] is True
    assert (await as_user(STUDENT, "DELETE", f"/updates/{item['id']}")).status_code == 204


async def test_past_questions_and_their_answers(as_user, monkeypatch, paper, units, db):  # noqa: F811
    made = (await as_user(FACULTY, "POST", "/updates", **EVAL)).json()
    at = f"/questions?task={made['id']}"
    found = (await study(as_user, STUDENT, "GET", f"{at}&part=backtracking")).json()
    assert found["paper"] is None and "n queens" in " ".join(item["text"] for item in found["items"])
    assert all("backtracking" in item["text"] for item in found["items"][:2])
    whole = (await study(as_user, STUDENT, "GET", at)).json()
    assert "2025" in whole["paper"] and [item["number"] for item in whole["items"]] == ["1", "2", "3"]
    assert (await study(as_user, ECE, "GET", at)).status_code == 404

    asked = []

    class Tutor:
        async def generate_text(self, system_prompt, user_prompt, *_, **__):
            asked.append(user_prompt)
            return "Place one queen in each row."

    monkeypatch.setattr(solution_service, "VERSION", f"study-{uuid4()}")
    monkeypatch.setattr(
        solution_service, "get_llm", lambda careful=False, review=False: Reviewer() if review else Tutor()
    )
    question = found["items"][0]["id"]
    for _ in range(2):
        solved = await study(as_user, STUDENT, "POST", f"/solutions/{question}")
        assert solved.json()["text"] == "Place one queen in each row."
        assert "Written by AI" in solved.json()["notes"][0]
    assert len(asked) == 1 and STUDENT not in asked[0]
    assert (await study(as_user, STUDENT, "POST", f"/solutions/{uuid4()}")).status_code == 404

    class Busy:
        async def generate_text(self, *_, **__):
            raise LLMUnavailable

    monkeypatch.setattr(solution_service, "VERSION", f"busy-{uuid4()}")
    monkeypatch.setattr(solution_service, "get_llm", lambda careful=False, review=False: Busy())
    busy = await study(as_user, STUDENT, "POST", f"/solutions/{question}")
    assert busy.status_code == 503 and "limit" in busy.json()["message"]


async def study(as_user, who, method, path, /, **body):  # noqa: F811
    return await as_user(who, method, f"/../study{path}", **body)


async def board(as_user) -> dict:  # noqa: F811
    response = await study(as_user, STUDENT, "GET", "")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def tutor(monkeypatch):
    """Writes the same answer each time and remembers what it was asked."""
    asked = []

    class Tutor:
        async def generate_text(self, system_prompt, user_prompt, *_, **__):
            asked.append(user_prompt)
            return "Place one queen in each row."

    monkeypatch.setattr(solution_service, "VERSION", f"study-{uuid4()}")
    monkeypatch.setattr(
        solution_service, "get_llm", lambda careful=False, review=False: Reviewer() if review else Tutor()
    )
    return asked


async def test_a_question_with_formulas_is_read_from_its_picture(as_user, tutor, monkeypatch, paper, db):  # noqa: F811
    question = await db.scalar(select(PyqQuestion).where(PyqQuestion.document_id == paper, PyqQuestion.position == 0))
    said = {"question": "1. Explain backtracking for the n queens problem of e^(-s)/(s^2 + 1).", "figure": "Node A"}
    pictures = []

    class Eyes:
        async def read_pictures(self, system_prompt, user_prompt, shown, response_schema):
            pictures.append(shown)
            if said["question"] == "busy":
                raise LLMUnavailable
            return response_schema(**said)

    monkeypatch.setattr(printed_question, "get_llm", lambda **_: Eyes())
    solve = f"/solutions/{question.id}"
    await study(as_user, STUDENT, "POST", solve)
    assert pictures == []  # Its text is good enough.

    text = f"{question.question_text} with \u222b {uuid4().int}"
    await db.execute(
        update(PyqQuestion).where(PyqQuestion.id == question.id).values(question_text=text, has_diagram=True)
    )
    await db.commit()
    for _ in range(2):
        solved = (await study(as_user, STUDENT, "POST", solve)).json()
    assert len(pictures) == 1 and len(pictures[0]) == 2 and pictures[0][0].startswith(b"\x89PNG")
    notes = "\n".join(solved["notes"])
    assert "> Explain backtracking for the n queens problem of e^(-s)/(s^2 + 1)." in notes and "Figure: Node A" in notes
    assert "e^(-s)/(s^2 + 1)" in tutor[-1] and "FIGURE\n<<<\nNode A" in tutor[-1]

    # A reading of another question, or none at all, leaves everything as it was.
    for wrong in ("Draw the circuit of an amplifier with feedback.", "busy"):
        said["question"] = wrong
        new = f"{question.question_text} with \u222b {uuid4().int}"
        await db.execute(update(PyqQuestion).where(PyqQuestion.id == question.id).values(question_text=new))
        await db.commit()
        solved = (await study(as_user, STUDENT, "POST", solve)).json()
        assert solution_service.FIGURE in solved["notes"] and new in tutor[-1]
