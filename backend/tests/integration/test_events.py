"""Event mails from the mailbox to the page and the chat."""

from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app.ai import event_reader
from app.ai.llm import LLMUnavailable
from app.connectors.mailbox import Fetched, MailboxProblem
from app.core.config import get_settings
from app.models import Event, EventMail, MailSender
from app.schemas.event import ExtractedEvent, ExtractedMail
from app.services import mail_service
from tests.unit.test_mail import raw

STUDENT, FACULTY, ADMIN = "student.cse@amrita.edu", "faculty.cse@amrita.edu", "admin@amrita.edu"
OSA = "osa@amrita.edu"


def day(ahead):
    return mail_service.today() + timedelta(ahead)


def said(value):
    return f"{value.day} {value:%B %Y}"


class Model:
    """Answers with what a test wrote down."""

    def __init__(self):
        self.mails, self.busy, self.asked = [], False, []

    async def generate_json(self, system, prompt, schema):
        if self.busy:
            raise LLMUnavailable
        self.asked.append(prompt)
        return self.mails.pop(0)


@pytest.fixture(autouse=True)
async def model(db, monkeypatch):
    script = Model()
    monkeypatch.setattr(event_reader, "get_llm", lambda *_, **__: script)
    monkeypatch.setattr(get_settings(), "events_mail_user", "events@example.org")
    monkeypatch.setattr(get_settings(), "events_mail_password", type(get_settings().jwt_secret_key)("abcd efgh"))
    yield script
    await db.rollback()
    for table in (Event, EventMail, MailSender):
        await db.execute(delete(table))
    await db.commit()


@pytest.fixture
def arrive(monkeypatch):
    """Puts mails into the mailbox and has the worker look."""
    number = 0

    async def _arrive(*mails):
        nonlocal number
        number += len(mails)
        monkeypatch.setattr(mail_service.mailbox, "fetch", lambda *_: Fetched("1", number, list(mails)))
        await mail_service.collect()
        await mail_service.read_waiting()

    return _arrive


@pytest.fixture
def call(client, sign_in):
    async def _call(who, method, path="", **options):
        response = await client.request(method, f"/events{path}", headers=(await sign_in(who))["headers"], **options)
        return response.json() if response.content and response.status_code < 400 else response.status_code

    return _call


async def trust(db, address=OSA, trusted=True):
    db.add(MailSender(address=address, trusted=trusted))
    await db.commit()


def hackathon(starts=9, register=5, title="HackAmrita", **more):
    fields = {"kind": "hackathon", "starts_on": str(day(starts)), "register_by": str(day(register)), "link": 1, **more}
    text = (
        f"<p>{title} is on {said(day(starts))}. Register by {said(day(register))} at https://forms.example.org/hack</p>"
    )
    return ExtractedMail(events=[ExtractedEvent(title=title, **fields)]), text


async def test_a_mail_of_a_trusted_sender_is_published_by_itself(db, arrive, call, model):
    await trust(db)
    read, text = hackathon()
    model.mails = [read]
    # Two people pass the same mail on.
    await arrive(raw(body=text), raw(body=text))
    assert len(model.asked) == 1
    page = await call(STUDENT, "GET")
    assert page["total"] == 1 and page["kinds"] == ["hackathon"]
    item = page["items"][0]
    assert (item["title"], item["starts_on"], item["register_by"]) == ("HackAmrita", str(day(9)), str(day(5)))
    assert item["link"] == "https://forms.example.org/hack"
    whole = await call(STUDENT, "GET", f"/{item['id']}")
    assert "Register by" in whole["original"] and "Link 1" not in whole["original"]
    assert (await call(STUDENT, "GET", "?kind=workshop"))["total"] == 0
    assert (await call(STUDENT, "GET", "?q=hackam"))["total"] == 1
    assert (await call(STUDENT, "GET", "?past=true"))["total"] == 0


async def test_unknown_and_faked_senders_wait_for_the_administrator(db, arrive, call, model):
    read, text = hackathon()
    await arrive(raw(body=text), raw(body=text, key="<2@x>", results=["mx.google.com; dkim=none"]))
    assert not model.asked and (await call(STUDENT, "GET"))["total"] == 0
    assert await call(FACULTY, "GET", "/mail") == 403
    report = await call(ADMIN, "GET", "/mail")
    assert sorted(mail["reason"] for mail in report["held"]) == ["New sender", "The sender could not be proven"]

    model.mails = [read]
    report = await call(ADMIN, "PUT", "/mail/senders", json={"address": " OSA@amrita.edu ", "trusted": True})
    # Trusting an address doesn't publish what somebody only signed with it.
    assert [mail["reason"] for mail in report["held"]] == ["The sender could not be proven"]
    assert report["senders"] == [{"address": OSA, "trusted": True}]
    await mail_service.read_waiting()
    assert (await call(STUDENT, "GET"))["total"] == 1
    report = await call(ADMIN, "DELETE", f"/mail/{report['held'][0]['id']}")
    assert report["held"] == []
    assert await call(ADMIN, "PUT", "/mail/senders", json={"address": "@gmail.com"}) == 422
    assert await call(FACULTY, "PUT", "/mail/senders", json={"address": "@amrita.edu"}) == 403


async def test_a_whole_domain_can_be_trusted_and_one_address_left_out(db, arrive, call, model):
    await trust(db, "@amrita.edu")
    await trust(db, "noise@amrita.edu", trusted=False)
    read, text = hackathon()
    model.mails = [read]
    await arrive(raw(body=text), raw(body=text, sender="noise@amrita.edu", key="<2@x>"))
    assert len(model.asked) == 1
    assert [row.sender for row in await db.scalars(select(EventMail).where(EventMail.status == "skipped"))] == [""]


async def test_personal_mails_leave_no_text_behind(db, arrive, model):
    await trust(db)
    model.mails = [ExtractedMail(personal=True), ExtractedMail()]
    await arrive(
        raw(body="<p>Your OTP is 4711</p>"),
        raw(body="<p>These two won: Ravi and Priya</p>", key="<2@x>"),
        raw(body="<p>The lift works again</p>", key="<3@x>"),
    )
    rows = list(await db.scalars(select(EventMail)))
    assert len(rows) == 3 and all(
        (row.status, row.body, row.subject, row.sender) == ("skipped", "", "", "") for row in rows
    )
    assert len(model.asked) == 2  # The first never reached a model.


async def test_mails_wait_while_no_model_is_free(db, arrive, call, model):
    await trust(db)
    read, text = hackathon()
    model.mails, model.busy = [read], True
    await arrive(raw(body=text))
    assert (await call(ADMIN, "GET", "/mail"))["waiting"] == 1
    model.busy = False
    await mail_service.read_waiting()
    assert (await call(STUDENT, "GET"))["total"] == 1


async def test_a_later_mail_changes_the_event(db, arrive, call, model):
    await trust(db)
    read, text = hackathon()
    later, changed = hackathon(starts=16, register=12)
    series, other = hackathon(starts=30, register=25)
    model.mails = [read, later, series]
    await arrive(raw(body=text), raw(body=changed, key="<2@x>", subject="HackAmrita: date extended"))
    page = await call(STUDENT, "GET")
    assert [(item["starts_on"], item["register_by"]) for item in page["items"]] == [(str(day(16)), str(day(12)))]
    whole = await call(STUDENT, "GET", f"/{page['items'][0]['id']}")
    assert said(day(16)) in whole["original"] and said(day(9)) in whole["original"]
    # The same name on another day, with no word of a change, is one more event.
    await arrive(raw(body=other, key="<3@x>"))
    assert (await call(STUDENT, "GET"))["total"] == 2


async def test_a_mailbox_that_fails_is_reported(monkeypatch, call):
    def refuse(*_):
        raise MailboxProblem("The mail server refused the address or its app password")

    monkeypatch.setattr(mail_service.mailbox, "fetch", refuse)
    await mail_service.collect()
    report = await call(ADMIN, "GET", "/mail")
    assert "app password" in report["problem"] and report["configured"]


async def test_one_broken_mail_does_not_stop_the_others(db, arrive, call, model, monkeypatch):
    await trust(db)
    read, text = hackathon()
    model.mails = [read]
    real = mail_service.read_mail
    monkeypatch.setattr(
        mail_service, "read_mail", lambda data, *rest: 1 / 0 if data == b"broken" else real(data, *rest)
    )
    await arrive(b"broken", raw(body=text))
    assert (await call(STUDENT, "GET"))["total"] == 1


async def test_questions_about_events(db, client, sign_in, arrive, call, model):
    await trust(db)
    first, text = hackathon()
    second, other = hackathon(starts=20, register=18, title="Robotics Workshop")
    second.events[0].kind = "workshop"
    model.mails = [first, second]
    await arrive(raw(body=text), raw(body=other, key="<2@x>"))
    headers = (await sign_in(STUDENT))["headers"]

    async def ask(message, conversation=None):
        body = {"message": message, "conversation_id": conversation}
        reply = (await client.post("/chat", json=body, headers=headers)).json()
        return reply["answer"] or reply["abstention_reason"], reply

    answer, reply = await ask("any hackathons coming up?")
    assert "HackAmrita" in answer and "Robotics" not in answer and "[1]" in answer
    assert reply["citations"][0]["source_url"].startswith("/events?open=")
    answer, _ = await ask("what is the last date to register?", reply["conversation_id"])
    assert said(day(5)) in answer
    answer, _ = await ask("upcoming events")
    assert "HackAmrita" in answer and "Robotics Workshop" in answer
    answer, _ = await ask("when is the robotics workshop")
    assert said(day(20)) in answer and "HackAmrita" not in answer
    answer, _ = await ask("how do i register for hackamrita")
    assert "https://forms.example.org/hack" in answer
    answer, _ = await ask("any guest lectures this month?")
    assert "No talks are listed" in answer and "mails reach this app" in answer

    # Nothing in these days, but the reader hears of the next one.
    answer, _ = await ask("any hackathons tomorrow?")
    assert answer.startswith("No hackathons are dated on") and "Coming up later" in answer and "HackAmrita" in answer
    talk = ExtractedEvent(title="Careers in Chip Design", kind="talk", when_text="this Friday")
    model.mails = [ExtractedMail(events=[talk])]
    await arrive(raw(body="<p>Guest lecture on Careers in Chip Design this Friday</p>", key="<3@x>"))
    answer, _ = await ask("any guest lecture this week?")
    assert "without an exact date" in answer and "Careers in Chip Design" in answer and "this Friday" in answer

    page = await call(STUDENT, "GET")
    hack = next(item["id"] for item in page["items"] if item["title"] == "HackAmrita")
    assert await call(STUDENT, "DELETE", f"/{hack}") == 403
    await call(ADMIN, "DELETE", f"/{hack}")
    assert "HackAmrita" not in (await ask("upcoming events"))[0]
