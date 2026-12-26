"""Question papers from upload to search and chat. The papers here are made up."""

from uuid import UUID

import pymupdf
import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import Document, PyqPaper, PyqQuestion
from app.services import document_service, pyq_service
from tests.integration.test_answers import (  # noqa: F401 - the fixtures are used by name
    ADMIN,
    CSE,
    ECE,
    WordVectors,
    ask,
    llm,
    models,
    no_documents,
    pdf,
)


@pytest.fixture(autouse=True)
def vectors(monkeypatch):
    monkeypatch.setattr(pyq_service, "get_embeddings", WordVectors)


def paper(year=2022, code="19CSE301", name="Database Management Systems", branch="Computer Science and Engineering"):
    return (
        f"B.Tech End Semester Examination, December {year}\nFifth Semester\n{branch}\n{code} {name}\n"
        f"1. Define a primary key. [2]\n2. Explain deadlock detection in {year}. [8]\nOR\n3. Explain deadlock prevention. [8]\n"
        "4. Describe two phase locking. [10]"
    )


async def upload(client, who, content=None, outcome="indexed", **fields) -> str:
    data = {"doc_type": "pyq", **fields}
    name = data.pop("filename", "paper.pdf")
    files = {"file": (name, content or pdf([paper()]), "application/pdf")}
    response = await client.post("/admin/documents/upload", data=data, files=files, headers=who["headers"])
    assert response.status_code == 202, response.text
    document_id = response.json()["document_id"]
    assert await document_service.ingest(UUID(document_id)) == outcome
    return document_id


async def search(client, who, **asked) -> dict:
    response = await client.post("/pyq/search", json=asked, headers=who["headers"])
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_topic_is_found_across_years_and_branches(client, sign_in):
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    await upload(client, admin)
    await upload(client, admin, pdf([paper(2021, "15CSE301", branch="Electronics and Communication Engineering")]))
    await upload(client, admin, pdf([paper(2023)]))
    await upload(client, admin, pdf([paper(2023, "19CSE311", "Operating Systems")]))
    found = await search(client, student, query="deadlock in dbms")
    assert (found["total"], found["subject"]) == (6, "Database Management Systems")
    assert {item["academic_year"] for item in found["items"]} == {2021, 2022, 2023}
    assert {branch for item in found["items"] for branch in item["branches"]} == {"CSE", "ECE"}
    assert all("deadlock" in item["text"] for item in found["items"])
    assert (await search(client, student, query="deadlock"))["total"] == 8
    assert (await search(client, student, query="photosynthesis"))["total"] == 0

    base = {"subject": "dbms"}
    for asked, total in (
        ({}, 12),
        ({"branches": ["ECE"]}, 4),
        ({"year_from": 2023, "year_to": 2022}, 8),
        ({"marks_min": 9}, 3),
        ({"exam_type": "mid_semester"}, 0),
        ({"subject": "thermodynamics"}, 0),
        ({"limit": 5, "offset": 10}, 12),
    ):
        assert (await search(client, student, **{**base, **asked}))["total"] == total, asked
    listed = await client.get("/pyq/papers", params={"subject": "dbms"}, headers=student["headers"])
    assert [(item["academic_year"], item["questions"]) for item in listed.json()["items"]] == [
        (2023, 4),
        (2022, 4),
        (2021, 4),
    ]
    choices = (await client.get("/pyq/choices", headers=student["headers"])).json()
    assert (choices["years"], choices["branches"], choices["papers"]) == ([2023, 2022, 2021], ["CSE", "ECE"], 4)


async def test_a_question_opens_with_its_picture(client, sign_in):
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    document_id = await upload(client, admin)
    item = (await search(client, student, query="deadlock prevention"))["items"][0]
    assert (item["number"], item["marks"], item["is_or_alternative"], item["exam_type"]) == (
        "3",
        8,
        True,
        "end_semester",
    )
    detail = (await client.get(f"/pyq/questions/{item['id']}", headers=student["headers"])).json()
    assert detail["title"] == "19CSE301 Database Management Systems, end semester 2022"
    page = f"/documents/{document_id}/page/1"
    box = ",".join(str(item["bbox"][side]) for side in ("x0", "y0", "x1", "y1"))
    crop = await client.get(page, params={"bbox": box}, headers=student["headers"])
    whole = await client.get(page, headers=student["headers"])
    assert crop.status_code == 200 and crop.content.startswith(b"\x89PNG")
    small, large = pymupdf.Pixmap(crop.content), pymupdf.Pixmap(whole.content)
    assert small.height < large.height / 8 and small.width < large.width
    for bad in ("1,2,3", "50,50,10,10", "a,b,c,d", "9000,9000,9100,9100"):
        assert (await client.get(page, params={"bbox": bad}, headers=student["headers"])).status_code in (404, 422)


async def test_papers_for_one_department_stay_there(client, sign_in):
    admin, cse, ece = await sign_in(ADMIN), await sign_in(CSE), await sign_in(ECE)
    await upload(client, admin, permitted_departments=["CSE"])
    item = (await search(client, cse, query="deadlock"))["items"][0]
    assert (await search(client, ece, query="deadlock"))["total"] == 0
    assert (await client.get(f"/pyq/questions/{item['id']}", headers=ece["headers"])).status_code == 404
    assert (await client.get("/pyq/papers", headers=ece["headers"])).json()["items"] == []
    assert (await client.get("/pyq/choices", headers=ece["headers"])).json()["subjects"] == []
    assert "No question papers" in (await ask(client, ece, "dbms previous year questions"))["abstention_reason"]
    assert (await client.post("/pyq/search", json={})).status_code == 401


async def test_given_facts_win_and_missing_ones_are_asked_for(client, sign_in, db):
    admin = await sign_in(ADMIN)
    failed = await upload(client, admin, pdf(["1. Define a pointer. [2]\n2. Define a tree. [2]"]), outcome="failed")
    error = await db.scalar(select(Document.error_message).where(Document.id == UUID(failed)))
    assert "course name" in error
    await upload(client, admin, academic_year=2019, exam_type="model", branch="ece, cse", subject_name="Databases")
    found = await db.scalar(select(PyqPaper))
    assert (found.academic_year, found.exam_type, found.branch, found.subject_name, found.subject_code, found.semester) == (
        2019, "model", "CSE,ECE", "Databases", "19CSE301", 5,
    )  # fmt: skip


async def test_reading_again_replaces_the_questions(client, sign_in, db):
    document_id = await upload(client, await sign_in(ADMIN))
    await document_service.ingest(UUID(document_id))
    assert await db.scalar(select(func.count(PyqQuestion.id))) == 4
    assert await db.scalar(select(func.count(PyqPaper.id))) == 1


async def test_the_chat_lists_questions_without_a_model(client, sign_in):
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    assert (
        "No question papers" in (await ask(client, student, "previous year questions on deadlock"))["abstention_reason"]
    )
    await upload(client, admin)
    reply = await ask(client, student, "previous year questions on deadlock in dbms")
    assert not reply["abstained"] and "Explain deadlock prevention." in reply["answer"]
    assert [source["page"] for source in reply["citations"]] == [1]
    assert "no question" in (await ask(client, student, "pyq on photosynthesis"))["abstention_reason"].lower()


async def test_papers_dropped_into_the_folder(tmp_path, monkeypatch, db):
    monkeypatch.setattr(get_settings(), "inbox_root", tmp_path / "inbox")
    folder = tmp_path / "inbox" / "pyq"
    folder.mkdir(parents=True)
    (folder / "dbms.pdf").write_bytes(pdf([paper()]))
    ctx: dict = {}
    await document_service.scan_inbox(ctx)
    await document_service.scan_inbox(ctx)
    document = await db.scalar(select(Document))
    assert (document.doc_type, document.source_origin) == ("pyq", "watched_folder")
    assert await document_service.ingest(document.id) == "indexed"
