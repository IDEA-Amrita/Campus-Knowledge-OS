"""Question papers from upload to search and chat. The papers here are made up."""

import zipfile
from types import SimpleNamespace
from uuid import UUID, uuid4

import pymupdf
import pytest
from sqlalchemy import func, select, update

from app.ai.llm import LLMUnavailable
from app.core.config import get_settings
from app.models import Document, PyqPaper, PyqQuestion, User
from app.schemas.auth import CurrentUser
from app.services import document_service, pyq_service, solution_service, tutor_service
from tests.integration.test_answers import (  # noqa: F401 - the fixtures are used by name
    ADMIN,
    CSE,
    ECE,
    Script,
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
    # The papers of a code that was named lead, whatever newer ones there are of the same course.
    assert (await search(client, student, query="15cse301"))["items"][0]["academic_year"] == 2021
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


async def test_a_word_file_is_read_as_a_paper_only(client, sign_in, tmp_path):
    lines = paper().split("\n")
    body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines)
    name = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    kinds = "http://schemas.openxmlformats.org/package/2006"
    office = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    with zipfile.ZipFile(tmp_path / "paper.docx", "w") as made:
        made.writestr(
            "[Content_Types].xml",
            f'<Types xmlns="{kinds}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-'
            f'package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="{office}.main+xml"/></Types>',
        )
        made.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{kinds}/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        )
        made.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{kinds}/relationships"/>')
        made.writestr("word/document.xml", f'<w:document xmlns:w="{name}"><w:body>{body}</w:body></w:document>')
    admin = await sign_in(ADMIN)
    content = (tmp_path / "paper.docx").read_bytes()
    await upload(client, admin, content, filename="paper.docx")
    found = await search(client, admin, query="deadlock detection")
    assert "Explain deadlock detection" in found["items"][0]["text"]
    files = {"file": ("notice.docx", content, office)}
    refused = await client.post(
        "/admin/documents/upload", data={"doc_type": "campus"}, files=files, headers=admin["headers"]
    )
    assert refused.status_code >= 400


async def test_the_chat_lists_questions_without_a_model(client, sign_in, llm):
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    assert (
        "No question papers" in (await ask(client, student, "previous year questions on deadlock"))["abstention_reason"]
    )
    await upload(client, admin)
    reply = await ask(client, student, "previous year questions on deadlock in dbms")
    assert not reply["abstained"] and "Explain deadlock prevention." in reply["answer"]
    assert [source["page"] for source in reply["citations"]] == [1]
    # Even when the planning model would rather make some up.
    llm.plan = {"question": "photosynthesis", "lookups": [{"tool": "tutor", "topic": "photosynthesis"}]}
    none = await ask(client, student, "pyq on photosynthesis")
    assert "no question" in none["abstention_reason"].lower() and none["suggestions"]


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


class Reviewer(Script):
    """Says what the test tells it, one answer for each solution."""

    def __init__(self, *said: list[str]):
        self.said = list(said)

    async def generate_json(self, system_prompt, user_prompt, response_schema, temperature=0.0):
        return response_schema(mistakes=self.said.pop(0) if self.said else [])


async def test_a_listed_question_is_solved_and_labelled(client, sign_in, llm, monkeypatch, db):
    monkeypatch.setattr(solution_service, "get_llm", lambda careful=False, review=False: Reviewer() if review else llm)
    llm.answer = "Use dp[1] = 2. Then stop."
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    document = await upload(client, admin)

    async def say(message, chat=None, who=student):
        body = {"message": message, "conversation_id": chat}
        return (await client.post("/chat", headers=who["headers"], json=body)).json()

    listed = await say("previous year questions on deadlock in dbms")
    chat = listed["conversation_id"]
    assert "1. Explain deadlock" in listed["answer"] and listed["suggestions"] == ["Answer question 1"]
    solved = await say("answer the first qn", chat)
    assert solved["intent"] == "solution" and "Written by AI" in solved["answer"]
    assert "dp[1] = 2" in solved["answer"] and "> Explain deadlock" in solved["answer"]
    assert [item["page"] for item in solved["citations"]] == [1]
    assert "Explain deadlock" in llm.prompts[-1] and "student" not in llm.prompts[-1].lower()

    asked = len(llm.prompts)
    assert (await say("answer the first qn", chat))["answer"] == solved["answer"]
    assert len(llm.prompts) == asked  # The same question is not worked out twice.
    following = await say("next question answer", chat)
    assert "> Explain deadlock" in following["answer"] and following["answer"] != solved["answer"]
    assert "Which question" in (await say("solve question 40", chat))["answer"]
    named = await say("explain the prevention one", chat)
    assert "> Explain deadlock prevention." in named["answer"]

    # The access is checked again when the question is opened.
    await db.execute(update(Document).where(Document.id == UUID(document)).values(permitted_departments=["ECE"]))
    await db.commit()
    assert (await say("answer the first qn", chat))["abstained"]


async def test_other_messages_are_no_requests_for_a_solution(db):
    student = CurrentUser.model_validate(await db.scalar(select(User).where(User.email == CSE)))
    history = [SimpleNamespace(role="assistant", evidence={"questions": [str(uuid4()), str(uuid4())]})]
    older = [*history, SimpleNamespace(role="assistant", evidence={})]
    for text in (
        "previous year questions on joins",
        "explain the first year fees",
        "how to answer the first semester exam",
    ):
        assert await solution_service.wanted(db, student, text, history) is None, text
    assert await solution_service.wanted(db, student, "answer the first qn", []) is None
    assert (await solution_service.wanted(db, student, "answer the first qn", older))[1] == 1
    for text, number in (
        ("solve q2", 2),
        ("ans 2nd question", 2),
        ("solution for the last one", 2),
        ("answer it", None),
    ):
        assert (await solution_service.wanted(db, student, text, history))[1] == number, text


async def test_wrong_sums_of_a_solution_are_corrected_or_named(client, sign_in, monkeypatch):
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    await upload(client, admin)
    drafts: list[str] = []
    prompts: list[str] = []

    class Tutor(Script):
        async def stream_text(self, system_prompt, user_prompt, temperature=0.1):
            prompts.append(user_prompt)
            yield drafts.pop(0)

    reviewer = Reviewer()
    monkeypatch.setattr(
        solution_service, "get_llm", lambda careful=False, review=False: reviewer if review else Tutor()
    )

    async def solve(number, *written):
        drafts[:] = written
        body = {"message": "previous year questions on deadlock in dbms"}
        chat = (await client.post("/chat", headers=student["headers"], json=body)).json()["conversation_id"]
        body = {"message": f"answer question {number}", "conversation_id": chat}
        return (await client.post("/chat", headers=student["headers"], json=body)).json()["answer"]

    answer = await solve(1, "x = 12 / 4 = 5", "x = 12 / 4 = 3")
    assert "= 3" in answer and "= 5" not in answer and "did not add up" not in answer
    assert "the left side is 3" in prompts[1]
    answer = await solve(2, "x = 12 / 4 = 5", "x = 12 / 4 = 6", "x = 12 / 4 = 7")
    assert "did not add up" in answer and "12 / 4 = 7" in answer
    reviewer.said = [["Step 3 comes after step 1."], []]
    answer = await solve(2, "T1 reads first.", "T2 reads first.")
    assert "T2 reads first." in answer and "doubts" not in answer and "Step 3 comes after step 1." in prompts[-1]
    monkeypatch.setattr(solution_service, "VERSION", "doubted")
    reviewer.said = [["Wrong order."]] * 3
    answer = await solve(2, "T1 reads first.", "T1 reads first!", "T1 still reads first.")
    assert "A second AI check doubts" in answer and "- Wrong order." in answer


async def test_a_topic_is_taught_with_real_questions_only(client, sign_in, llm, monkeypatch):
    reviewer = Reviewer(["Step 2 is wrong."])
    monkeypatch.setattr(tutor_service, "get_llm", lambda lesson=False, review=False: reviewer if review else llm)
    monkeypatch.setattr(tutor_service, "VERSION", str(uuid4()))
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    await upload(client, admin)

    async def say(message, chat=None):
        body = {"message": message, "conversation_id": chat}
        return (await client.post("/chat", headers=student["headers"], json=body)).json()

    llm.answer = "Two transactions wait for each other, as in a[1]."
    llm.plan = {
        "question": "Teach deadlock",
        "lookups": [{"tool": "tutor", "topic": "deadlock", "course": "Database Management Systems"}],
    }
    taught = await say("teach me deadlock using pyqs")
    assert taught["intent"] == "tutor" and taught["answer"].startswith("*Written by AI")
    assert "Explain deadlock" in llm.prompts[-1] and tutor_service.NO_PAST not in taught["answer"]
    lesson, listed = taught["answer"].split(tutor_service.DIVIDER)
    assert "Step 2 is wrong." in lesson and "Explain deadlock" in listed and taught["citations"]

    # A lesson is no list to choose from, but its questions can be solved by number.
    llm.answer = "Simply put, both wait."
    simpler = await say("explain it more simply", taught["conversation_id"])
    assert simpler["intent"] == "tutor" and "both wait" in simpler["answer"] and simpler["for_gemini"] is None

    llm.plan = {"question": "Teach zymurgy", "lookups": [{"tool": "tutor", "topic": "zymurgy"}]}
    without = await say("teach me zymurgy using pyqs")
    assert tutor_service.NO_PAST in without["answer"] and not without["citations"]
    assert "PAST EXAM QUESTIONS none" in llm.prompts[-1]

    # What was already written stays when the model breaks off.
    async def breaks_off(*_, **__):
        yield "A long lesson. " * 60
        raise LLMUnavailable

    with monkeypatch.context() as patch:
        patch.setattr(llm, "stream_text", breaks_off)
        kept = await say("teach me xylography")
        assert "A long lesson." in kept["answer"] and tutor_service.BROKEN_OFF in kept["answer"]
        assert kept["suggestions"] == ["Continue the lesson"]

    llm.answer = None
    llm.plan = {"question": "Teach yodelling", "lookups": [{"tool": "tutor", "topic": "yodelling"}]}
    full = await say("teach me yodelling")
    assert full["abstained"] and "Teach yodelling" in full["for_gemini"]


async def test_a_message_about_nothing_gets_no_campus_facts(client, sign_in, llm):
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    await upload(client, admin)
    llm.plan = {"question": "How are you?", "reply": "Dr. X teaches it.", "off_topic": True, "lookups": []}
    for message in ("sughalle?", "wntha mwone", "who won the world cup"):
        reply = (await client.post("/chat", headers=student["headers"], json={"message": message})).json()
        assert reply["answer"].startswith("I can only help with your studies") and not reply["citations"]


async def test_what_is_asked_most_is_counted(client, sign_in, llm):
    admin, student = await sign_in(ADMIN), await sign_in(CSE)
    await upload(client, admin)
    llm.plan = {"question": "x", "lookups": [{"tool": "papers", "course": "Mechanics of Solids"}]}
    body = {"message": "important topics for mechanics of solids"}
    reply = (await client.post("/chat", headers=student["headers"], json=body)).json()
    assert reply["abstained"] and "I have papers of" in reply["abstention_reason"] and reply["suggestions"]
