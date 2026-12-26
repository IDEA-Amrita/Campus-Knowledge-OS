"""One story through every part: an administrator adds documents of each kind, and each reader gets only their own."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import AuditLog
from app.services import pyq_service
from tests.integration.test_answers import (  # noqa: F401 - the fixtures are used by name
    ADMIN,
    CSE,
    CSE_ADMIN,
    ECE,
    SYLLABUS,
    WordVectors,
    ask,
    llm,
    models,
    no_documents,
    pdf,
    ready,
)
from tests.integration.test_notices import NOW, day, decide, feed, no_model, text  # noqa: F401
from tests.integration.test_notices import upload as upload_notice
from tests.integration.test_papers import paper, search
from tests.integration.test_papers import upload as upload_paper


@pytest.fixture(autouse=True)
def paper_vectors(monkeypatch):
    monkeypatch.setattr(pyq_service, "get_embeddings", WordVectors)


async def test_from_upload_to_answer_for_every_kind_of_document(client, sign_in, db, llm):  # noqa: F811
    manager, platform = await sign_in(CSE_ADMIN), await sign_in(ADMIN)
    student, outsider = await sign_in(CSE), await sign_in(ECE)

    # A department administrator adds one of each. All of it belongs to CSE.
    curriculum = str(await ready(client, manager, pdf(SYLLABUS), title="B.Tech CSE"))
    question_paper = await upload_paper(client, manager, pdf([paper(2022, "23CSE214", "Operating Systems")]))
    notice = await upload_notice(client, manager, text())
    listed = (await client.get("/admin/documents", headers=manager["headers"])).json()
    assert {item["doc_type"]: item["status"] for item in listed["items"]} == {
        "curriculum": "indexed", "pyq": "indexed", "notice": "indexed",
    }  # fmt: skip

    # The curriculum answers from its records, with the page that says so.
    llm.plan = None
    reply = await ask(client, student, "How many credits is 23CSE214?")
    source = reply["citations"][0]
    assert "4 credits" in reply["answer"] and (source["document_id"], source["page"]) == (curriculum, 1)
    follow_up = await ask(client, student, "syllabus of 23CSE211", reply["conversation_id"])
    assert "Greedy method" in follow_up["answer"]

    # A notice waits for a person, then reaches the feed, the chat and a reminder.
    assert await feed(client, student) == []
    await decide(client, manager, notice)
    assert await feed(client, student) == ["Library Book Return"]
    llm.plan = {"question": "library books", "lookups": [{"tool": "search", "query": "return borrowed books library"}]}
    llm.answer = f"Return them by {day(10)} [1]."
    reply = await ask(client, student, "when must i return library books")
    assert reply["citations"][0]["document_id"] == notice["document_id"]
    remind = {
        "action_id": notice["actions"][0]["id"],
        "remind_at": f"{NOW + timedelta(days=5)}T09:00:00+05:30",
        "confirmed_by_user": True,
    }
    made = await client.post(f"/notices/{notice['id']}/reminders", json=remind, headers=student["headers"])
    assert made.status_code in (200, 201), made.text
    mine = (await client.get("/notices/reminders/me", headers=student["headers"])).json()["items"]
    assert len(mine) == 1

    # A question from the paper opens as it was printed.
    found = await search(client, student, query="deadlock prevention in operating systems")
    item = found["items"][0]
    box = ",".join(str(item["bbox"][side]) for side in ("x0", "y0", "x1", "y1"))
    page = f"/documents/{question_paper}/page/{item['page_number']}"
    crop = await client.get(page, params={"bbox": box}, headers=student["headers"])
    assert crop.status_code == 200 and crop.content.startswith(b"\x89PNG")

    # A student of another department finds none of it by any way in.
    for document in (curriculum, question_paper, notice["document_id"]):
        assert (await client.get(f"/documents/{document}/page/1", headers=outsider["headers"])).status_code == 403
    assert await feed(client, outsider) == []
    assert (await search(client, outsider, query="deadlock prevention"))["total"] == 0
    assert (await client.get("/curriculum/courses", headers=outsider["headers"])).json()["items"] == []
    for question in ("How many credits is 23CSE214?", "when must i return library books"):
        assert not (await ask(client, outsider, question))["citations"]
    assert (await client.get(f"/pyq/questions/{item['id']}", headers=outsider["headers"])).status_code == 404
    # Nor can anyone read a conversation of somebody else.
    talk = f"/chat/conversations/{reply['conversation_id']}"
    assert (await client.get(talk, headers=outsider["headers"])).status_code == 404

    # Every step left a trace that only the platform administrator can read.
    seen = (await client.get("/admin/audit-log", params={"limit": 100}, headers=platform["headers"])).json()["items"]
    actions = {entry["action"] for entry in seen}
    assert {"document.uploaded", "query.executed", "auth.login"} <= actions and any(
        "notice" in name for name in actions
    )
    assert (await client.get("/admin/audit-log", headers=manager["headers"])).status_code == 403
    assert await db.scalar(select(AuditLog.id).limit(1))
