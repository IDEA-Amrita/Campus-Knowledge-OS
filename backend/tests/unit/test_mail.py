"""Mails: who sent them, what is left out, and which dates of a model are believed."""

from datetime import date
from email.message import EmailMessage

import pytest

from app.ai.event_reader import checked, printed_days
from app.connectors import mailbox
from app.processing.common.mail import read_mail, without_people
from app.schemas.event import ExtractedEvent

GOOGLE = "mx.google.com"
SENT = date(2026, 12, 27)
SAFE = (
    "https://ind01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fforms.example.org%2Fhack&data=05%7C"
    "cb.en.u4cse25001%40cb.students.amrita.edu%7C1"
)
BODY = f"""<html><head><style>p {{color:red}}</style></head><body><p>Dear Students,</p>
<p>The coding club invites you to <b>HackAmrita 2027</b>, a 24 hour hackathon.</p>
<table><tr><td>Date</td><td>9th &amp; 10th January</td></tr><tr><td>Venue</td><td>Amriteshwari Hall</td></tr></table>
<p>Date: 9th January 2027</p><p>Register by 5 January 2027 <a href="{SAFE}">here</a>.</p>
<p>Contact: Ravi 98765 43210</p><p>Mail not-a-real-address@gmail.com or codingclub@amrita.edu</p>
<p>Regards,</p><p>Ravi Kumar</p><p>Student, CSE</p></body></html>"""


def raw(
    body=BODY, sender="Student Affairs <osa@amrita.edu>", results=None, subject="Fwd: HackAmrita 2027", key="<1@x>"
):
    message = EmailMessage()
    if results is None:
        results = [f"{GOOGLE}; dkim=pass header.i=@amrita.edu header.s=s1; spf=pass smtp.mailfrom=osa@amrita.edu"]
    for result in results:
        message["Authentication-Results"] = result
    message["From"], message["To"], message["Subject"] = sender, "events@example.org", subject
    message["Message-ID"], message["Date"] = key, "Sun, 27 Dec 2026 10:00:00 +0530"
    message.set_content("Plain text")
    message.add_alternative(body, subtype="html")
    return message.as_bytes()


def read(**options):
    return read_mail(raw(**options), GOOGLE, lambda path, kind: "")


def test_a_mail_keeps_the_event_and_leaves_out_people():
    mail = read()
    assert (mail.sender, mail.subject, mail.proven, mail.personal) == ("osa@amrita.edu", "HackAmrita 2027", True, False)
    assert (
        "Date: 9th & 10th January\nVenue: Amriteshwari Hall" in mail.body
        and "Date: 9th January 2027" in mail.body
        and "Amriteshwari Hall" in mail.body
    )
    assert "codingclub@amrita.edu" in mail.body
    for hidden in ("98765", "Ravi", "not-a-real", "Dear", "color:red", "cb.en.u4", "safelinks"):
        assert hidden not in mail.body, hidden
    assert "Link 1: here https://forms.example.org/hack" in mail.body


def test_extra_closing_elements_do_not_end_the_text():
    mail = read(body="<p>One</p></p></div></div></div><p>Workshop on 8 January 2027</p>")
    assert "Workshop on 8 January 2027" in mail.body


def test_a_mail_that_is_one_large_table_keeps_its_lines():
    inner = "<p>Dear students,</p><p>" + "Learn robotics with us. " * 9 + "</p><p>Regards,</p><p>Ravi Kumar</p>"
    mail = read(body=f"<table><tr><td><table><tr><td>{inner}</td></tr></table></td></tr></table>")
    assert mail.body.startswith("Learn robotics") and "Ravi" not in mail.body and "Dear" not in mail.body


@pytest.mark.parametrize(
    "results, proven",
    [
        ([], False),
        ([f"{GOOGLE}; dkim=fail header.i=@amrita.edu"], False),
        ([f"{GOOGLE}; dkim=pass header.i=@evil.org"], False),
        ([f"{GOOGLE}; dkim=pass header.i=@notamrita.edu"], False),
        ([f"{GOOGLE}; dkim=pass header.d=edu"], False),
        ([f"{GOOGLE}; dmarc=pass (p=NONE) header.from=amrita.edu"], True),
        ([f"{GOOGLE}; dmarc=pass header.from=amrita.edu.evil.org"], False),
        (["evil.org; dkim=pass header.i=@amrita.edu"], False),
        # Only the result on top is the one of the server that received the mail.
        ([f"{GOOGLE}; dkim=none", f"{GOOGLE}; dkim=pass header.i=@amrita.edu"], False),
        ([f'{GOOGLE}; spf=pass smtp.mailfrom="a; dkim=pass header.i=@amrita.edu"'], False),
    ],
)
def test_only_a_checked_signature_proves_the_sender(results, proven):
    assert read(results=results).proven is proven


def test_a_department_is_covered_by_the_signature_of_the_university():
    assert read(sender="CIR <cir@cb.amrita.edu>").proven


@pytest.mark.parametrize(
    "text, personal",
    [
        ("Your OTP is 123456", True),
        ("Your semester fee is overdue", True),
        ("Selected: CB.EN.U4CSE25001", True),
        ("Your attendance is below 75%", True),
        ("Your attendance is mandatory for the talk on 5 January", False),
        ("The registration fee is Rs. 100", False),
    ],
)
def test_personal_mails_are_noticed(text, personal):
    assert read(body=f"<p>{text}</p>").personal is personal


def test_the_text_of_a_passed_on_mail_comes_after_its_head():
    text = "See below\nThanks,\nRavi\nFrom: Club <club@amrita.edu>\nSent: Sunday\nTo: All\nSubject: Quiz\nQuiz on 4 January"
    assert without_people(text) == "See below\nQuiz on 4 January"
    assert without_people("Dear students, join us on 5 January") == "Dear students, join us on 5 January"


def test_days_are_found_in_many_forms():
    text = "January 5-7, 9th & 10th Feb, 3-Mar-2027, April 1st and 2nd, 12/05/2027"
    assert printed_days(text) >= {(5, 1), (7, 1), (9, 2), (10, 2), (3, 3), (1, 4), (2, 4), (12, 5)}


def event(**fields):
    return ExtractedEvent(**{"title": "HackAmrita", "kind": "hackathon", **fields})


def test_only_what_the_mail_says_is_kept():
    body = "HackAmrita on 9 January at 10:00 am in Amriteshwari Hall. Register by 5 January.\nLink 1:  https://a.example.org/x"
    kept = checked(
        event(
            starts_on="2027-01-09", ends_on="2027-01-12", register_by="2026-01-05", starts_at="10:00", link=1,
            venue="Pandal", organiser="Google", summary="Win 50000 rupees.",
        ), "Hackathon", body, SENT,
    )  # fmt: skip
    # The year was not printed, so it is the next such day. The rest is made up.
    assert (kept["starts_on"], kept["register_by"]) == (date(2027, 1, 9), date(2027, 1, 5))
    assert kept["link"] == "https://a.example.org/x" and str(kept["starts_at"]) == "10:00:00"
    assert [kept[name] for name in ("ends_on", "venue", "organiser", "summary")] == [None] * 4
    assert kept["current_until"] == date(2027, 1, 9)


def test_a_day_without_a_date_stays_in_the_words_of_the_mail():
    kept = checked(event(starts_on="2027-01-01", when_text="this Friday"), "", "HackAmrita this Friday", SENT)
    assert kept["starts_on"] is None and kept["when_text"] == "this Friday"
    assert checked(event(title="Something else"), "", "HackAmrita this Friday", SENT) is None


class Box:
    """The parts of an IMAP server that are used."""

    def __init__(self, mails, validity=b"7"):
        self.mails, self.validity, self.readonly = mails, validity, None

    def login(self, user, password):
        if password != "right":
            raise mailbox.imaplib.IMAP4.error("no")

    def select(self, name, readonly):
        self.readonly = readonly

    def response(self, name):
        return name, [self.validity]

    def uid(self, command, *rest):
        if command == "SEARCH":
            first = int(rest[0].split()[1].split(":")[0]) if rest[0].startswith("UID") else 0
            found = [number for number in self.mails if number >= first] or list(self.mails)[-1:]
            return "OK", [" ".join(map(str, found)).encode()]
        mail = self.mails[int(rest[0])]
        if "SIZE" in rest[1]:
            return "OK", [f"1 (UID {rest[0]} RFC822.SIZE {len(mail)})".encode()]
        assert "PEEK" in rest[1]  # Reading must not mark a mail as seen.
        return "OK", [(b"1 (BODY[] {3}", mail), b")"]

    def logout(self):
        pass


def test_the_mailbox_is_only_read_and_goes_on_after_the_last_mail(monkeypatch):
    box = Box({3: b"a", 5: b"b"})
    monkeypatch.setattr(mailbox.imaplib, "IMAP4_SSL", lambda host, timeout: box)
    found = mailbox.fetch("h", "u", "right", None, SENT)
    assert (found.validity, found.last, found.messages, box.readonly) == ("7", 5, [b"a", b"b"], True)
    assert mailbox.fetch("h", "u", "right", ("7", 5), SENT).messages == []
    assert mailbox.fetch("h", "u", "right", ("7", 3), SENT).messages == [b"b"]
    assert mailbox.fetch("h", "u", "right", ("6", 5), SENT).messages == [b"a", b"b"]  # Another mailbox.
    monkeypatch.setattr(mailbox, "LARGEST", 0)
    assert mailbox.fetch("h", "u", "right", None, SENT).too_large == 2
    with pytest.raises(mailbox.MailboxProblem, match="app password"):
        mailbox.fetch("h", "u", "wrong", None, SENT)
