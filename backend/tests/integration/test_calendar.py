"""Holidays and working Saturdays, asked in chat. No language model is needed."""

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import update

from app.models import CampusChunk, Document
from app.services.chat_service import INDIA
from app.services.lookup_service import DAYS
from tests.integration.test_answers import ADMIN, CSE, ask, llm, models, no_documents, pdf, ready  # noqa: F401
from tests.integration.test_teachers import week  # noqa: F401 - used by name


def day(when: date, **changes):
    plain = {"date": when.isoformat(), "holiday": False, "status": "", "notes": "", "follows": None, "page": 1}
    return plain | changes


@pytest.fixture
async def calendar(client, sign_in, db, week):  # noqa: F811
    today = datetime.now(INDIA).date()
    days = [
        day(today, notes="Monday's Timetable", follows="Monday"),
        day(today + timedelta(1), holiday=True, status="Holiday - Christmas"),
        day(today + timedelta(2)),
        day(today + timedelta(3), holiday=True, status="Pongal - Holiday"),
        day(today + timedelta(7), notes="Commencement of Even Sem for All II yr"),
        day(today + timedelta(8), notes="Mid Term Examinations for All higher semester commences"),
        *(day(today + timedelta(n), notes="Winter Break") for n in (4, 5, 6)),
    ]
    document = await ready(
        client, await sign_in(ADMIN), pdf(["Academic calendar"]), doc_type="campus", title="Academic calendar",
        department_code="", regulation_year="",
    )  # fmt: skip
    details = {"category": "academic_calendar", "extraction": {"calendar": days}}
    await db.execute(update(Document).where(Document.id == document).values(metadata_json=details))
    await db.commit()
    return today


async def test_holidays(client, sign_in, llm, calendar):  # noqa: F811
    llm.plan = None
    student = await sign_in(CSE)

    async def say(message):
        reply = await ask(client, student, message)
        assert reply["citations"], reply
        return reply["answer"]

    assert "is a holiday (Christmas)" in await say("is tomorrow a holiday?")
    assert "follows Monday's timetable" in await say("is today a working day")
    assert "is a working day" in await say("day after tomorrow is college open?")
    both = await say("upcoming holidays")
    assert both.index("Christmas") < both.index("Pongal")
    assert both.count("Winter Break") == 1
    begins = calendar + timedelta(7)
    even = await say("when does the 4th semester start")
    assert "even semester of second years" in even and f"{begins:%A} {begins.day} {begins:%B %Y}" in even
    midterm = await say("when do mid sem exams start?")
    assert "midterm exams of third years" in midterm and f"{calendar + timedelta(8):%B %Y}" in midterm
    assert (await say("when is the winter break")).startswith("The winter break is from ")
    assert "Pongal" not in await say("when is the next holiday")
    off = await say("is velraj free tomorrow at slot 4")
    assert "is a holiday (Christmas)" in off and "regular timetable" in off
    # Today runs as a Monday, whatever day it is.
    classes = await say("cse b sem 4 classes today")
    assert "follows Monday's timetable" in classes and "Graphs" in classes and "Systems" not in classes


async def test_which_timetable_a_date_follows(client, sign_in, llm, calendar):  # noqa: F811
    llm.plan = None
    student = await sign_in(CSE)

    async def say(ahead, words="{} which day's timetable"):
        when = calendar + timedelta(ahead)
        return when, await ask(client, student, words.format(f"{when:%b} {when.day} {when.year}".lower()))

    _, today = await say(0)
    assert "follows Monday's timetable" in today["answer"]
    when, plain = await say(2)
    regular = (
        f"It follows the regular {when:%A} timetable" if when.weekday() < 5 else "doesn't say which day's timetable"
    )
    assert f"{when:%A} {when.day} {when:%B %Y} is a working day" in plain["answer"] and regular in plain["answer"]
    assert "is a holiday (Christmas)" in (await say(1))[1]["answer"]
    assert "is in the winter break" in (await say(4, "is there class on {}"))[1]["answer"]
    _, outside = await say(400)
    assert outside["abstained"] and "runs from" in outside["abstention_reason"]


async def test_a_holiday_by_its_name(client, sign_in, llm, calendar):  # noqa: F811
    llm.plan = None
    student = await sign_in(CSE)
    christmas = (await ask(client, student, "christmas leave?"))["answer"]
    assert "is a holiday (Christmas)" in christmas and "Pongal" not in christmas
    assert "(Pongal)" in (await ask(client, student, "when is pongal"))["answer"]
    assert "(Pongal)" in (await ask(client, student, "next holiday after christmas"))["answer"]
    summer = await ask(client, student, "summer vacation dates")
    assert summer["abstained"] and "summer vacation" in summer["abstention_reason"]  # Never the winter break.


async def test_dates_become_weekdays(client, sign_in, llm, calendar):  # noqa: F811
    llm.plan = None
    ahead = next(calendar + timedelta(n) for n in range(4, 12) if (calendar + timedelta(n)).weekday() == 0)
    reply = await ask(client, await sign_in(CSE), f"cse b sem 4 classes on {ahead.day} {ahead:%B}")
    assert "Graphs" in reply["answer"] and "Systems" not in reply["answer"] and DAYS[1] in reply["answer"]


async def test_office_numbers(client, sign_in, db, llm, no_documents):  # noqa: F811
    llm.plan = None
    book = "Intercom\nMs. A, Deputy Librarian | Central Library | extension 5910\nOffice, Central Library | Central Library | extension 5911\nClinic | Emergency | extension 5800"
    document = await ready(
        client,
        await sign_in(ADMIN),
        pdf(["Intercom"]),
        doc_type="campus",
        title="Intercom",
        department_code="",
        regulation_year="",
    )
    await db.execute(update(Document).where(Document.id == document).values(metadata_json={"category": "intercom"}))
    await db.execute(update(CampusChunk).where(CampusChunk.document_id == document).values(content=book))
    await db.commit()
    answer = (await ask(client, await sign_in(CSE), "what is the intercom number of the library"))["answer"]
    assert answer.index("5911") < answer.index("5910") and "5800" not in answer


async def test_unusual_words_are_read_again_in_plain_ones(client, sign_in, llm, calendar):  # noqa: F811
    """A model may word the question again, but the answer still comes from the records."""
    llm.plan = {"question": "Is tomorrow a holiday?", "lookups": [{"tool": "search", "query": "holiday tomorrow"}]}
    llm.answer = "Tomorrow is a working day. [1]"
    reply = await ask(client, await sign_in(CSE), "ente ponnu machane nthayalum leave kittumo nale")
    assert llm.prompts, "the message was meant to be one that only a model can read"
    assert "is a holiday (Christmas)" in reply["answer"] and reply["citations"]
