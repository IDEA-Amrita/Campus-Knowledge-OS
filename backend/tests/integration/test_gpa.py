"""The GPA calculator, from the upload of a curriculum to the page and the chat."""

import pytest

from tests.integration.test_answers import (  # noqa: F401 - the fixtures are used by name
    ADMIN,
    CSE,
    ECE,
    SYLLABUS,
    ask,
    llm,
    models,
    no_documents,
    pdf,
    ready,
)

GRADES = [
    ("O", "10.00", "Outstanding"), ("A+", "9.50", "Excellent"), ("A", "9.00", "Very Good"), ("B+", "8.00", "Good"),
    ("B", "7.00", "Above Average"), ("C", "6.00", "Average"), ("P", "5.00", "Pass"), ("F", "0.00", "Fail"),
]  # fmt: skip


@pytest.fixture
async def documents(client, sign_in):
    admin = await sign_in(ADMIN)
    await ready(client, admin, pdf(SYLLABUS), title="B.Tech Computer Science and Engineering")
    rows = [f"Letter Grade: {one} | Grade Points: {points} | Grade Description: {said}" for one, points, said in GRADES]
    page = "\n".join(["Semester Grade Point Average (SGPA) is computed as below", *rows])
    await ready(client, admin, pdf([page]), doc_type="campus", title="Exam cell: Grade explanation certificate")


async def test_the_page(client, sign_in, documents):
    headers = (await sign_in(CSE))["headers"]
    plan = (await client.get("/gpa", headers=headers)).json()
    assert (plan["programme"], plan["semester"], plan["credits"]) == ("CSE", 4, 11)
    assert [course["name"] for course in plan["courses"]][-1] == "Professional Elective I"
    assert plan["grades"]["A+"] == 9.5 and plan["rules"]["page"] == plan["formula"]["page"] == 1

    grades = {"23CSE211": "A", "23CSE214": "B+", plan["courses"][-1]["key"]: "O"}
    asked = {"semester": 4, "grades": grades, "cgpa": "7.8", "credits_before": "64", "target": "8"}
    result = (await client.post("/gpa", json=asked, headers=headers)).json()
    assert result["sgpa"] == 8.91 and result["cgpa"] == 7.96  # 98 / 11 and (499.2 + 98) / 75
    assert result["target"]["needed"] == 9.17 and result["target"]["grade"] == "A+"
    assert result["steps"][0].endswith("98 \u00f7 11 = 8.91")

    few = (await client.post("/gpa", json={"grades": {"23CSE211": "A"}}, headers=headers)).json()
    assert few["sgpa"] == 9 and few["cgpa"] is None and len(few["missing"]) == 2
    assert (await client.post("/gpa", json={"grades": {"23CSE211": "Z"}}, headers=headers)).status_code == 422
    assert (await client.post("/gpa", json={"cgpa": "11"}, headers=headers)).status_code == 422
    assert (await client.get("/gpa")).status_code == 401


async def test_the_chat_goes_on_with_the_grades(client, sign_in, llm, documents):  # noqa: F811
    llm.plan = None  # No language model is asked.
    student = await sign_in(CSE)
    first = await ask(client, student, "os A daa B+ what will be my sgpa")
    assert "**Expected SGPA: 8.50** over the 2 courses you named" in first["answer"]
    assert {one["document_name"] for one in first["citations"]} == {
        "B.Tech Computer Science and Engineering",
        "Exam cell: Grade explanation certificate",
    }
    second = await ask(client, student, "what if os is O", first["conversation_id"])
    assert "**Expected SGPA: 9.00**" in second["answer"]
    whole = await ask(client, student, "A in all subjects", first["conversation_id"])
    assert "**Expected SGPA: 9.00**, semester 4" in whole["answer"] and "Not counted" not in whole["answer"]


async def test_a_curriculum_that_others_may_not_see(client, sign_in):
    admin = await sign_in(ADMIN)
    await ready(client, admin, pdf(SYLLABUS), title="B.Tech CSE", permitted_departments="CSE")
    other = (await client.get("/gpa?programme=CSE", headers=(await sign_in(ECE))["headers"])).json()
    assert other["programmes"] == [] and other["programme"] is None and other["courses"] == []
