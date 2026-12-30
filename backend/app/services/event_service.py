"""Events that came by mail: the page that lists them, and questions about them in the chat."""

import re
from datetime import date, time, timedelta
from difflib import get_close_matches
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models import Event, EventMail
from app.schemas.auth import CurrentUser
from app.schemas.event import EventDetail, EventItem, EventKind, EventList
from app.services import audit, mail_service
from app.services.class_service import _day, _window
from app.services.lookup_service import Found
from app.services.search_service import Evidence

PAGE = "/events"  # Where a source of an answer opens.
MOST_IN_CHAT = 10
MISSING = AppError(404, "NOT_FOUND", "That event doesn't exist any more")

# --- The page ---------------------------------------------------------------------------------------


def _next_day() -> Any:
    """The day that counts next for a reader: the last one to register, then the event itself."""
    return func.coalesce(func.least(Event.register_by, Event.starts_on), Event.current_until)


def _item(event: Event, mail: EventMail) -> EventItem:
    values = {name: getattr(event, name) for name in EventItem.model_fields if name != "received_at"}
    return EventItem.model_validate({**values, "received_at": mail.received_at})


async def listing(
    db: AsyncSession, today: date, past: bool, kind: EventKind | None, words: str, limit: int, request_id: str
) -> EventList:
    shown: list[ColumnElement[bool]] = [~Event.hidden]
    shown.append(Event.current_until < today if past else Event.current_until >= today)
    kinds = list(await db.scalars(select(Event.kind).where(*shown).distinct().order_by(Event.kind)))
    if kind:
        shown.append(Event.kind == kind)
    for word in words.split()[:6]:
        fields = (Event.title, Event.summary, Event.organiser, Event.venue)
        shown.append(or_(*(field.icontains(word, autoescape=True) for field in fields)))
    total = await db.scalar(select(func.count()).select_from(Event).where(*shown)) or 0
    order = Event.current_until.desc() if past else _next_day()
    rows = await db.execute(
        select(Event, EventMail)
        .join(EventMail, EventMail.id == Event.mail_id)
        .where(*shown)
        .order_by(order, Event.title)
        .limit(limit)
    )
    items = [_item(event, mail) for event, mail in rows]
    return EventList(items=items, total=total, kinds=kinds, request_id=request_id)


async def detail(db: AsyncSession, event_id: UUID, request_id: str) -> EventDetail:
    found = (
        await db.execute(
            select(Event, EventMail)
            .join(EventMail, EventMail.id == Event.mail_id)
            .where(Event.id == event_id, ~Event.hidden)
        )
    ).first()
    if found is None:
        raise MISSING
    event, mail = found
    item = _item(event, mail).model_dump()
    original = re.sub(r"^Link \d+: ", "", mail.body, flags=re.M)
    return EventDetail(**item, subject=mail.subject, original=original, request_id=request_id)


async def hide(db: AsyncSession, request: Request, user: CurrentUser, event_id: UUID) -> None:
    event = await db.scalar(select(Event).where(Event.id == event_id, ~Event.hidden))
    if event is None:
        raise MISSING
    event.hidden = True
    audit.record(db, request, "event.hidden", user.id, "event", event_id)
    await db.commit()


# --- In the chat ------------------------------------------------------------------------------------

_KINDS: tuple[tuple[str, str, str], ...] = (
    ("hackathon", "hackathons", r"hackath?on+s?|hackthons?|hacthaons?|ideathons?"),
    ("workshop", "workshops", r"workshops?|bootcamps?|hands[- ]on sessions?"),
    ("talk", "talks", r"(?:guest )?(?:talks?|lectures?)|seminars?|webinars?"),
    ("competition", "competitions", r"competitions?|contests?"),
    (
        "placement",
        "placement events",
        r"(?:placement|internship|recruitment) (?:drives?|talks?|events?|mails?|offers?)",
    ),
    ("fest", "fests", r"(?:tech|cultural|college)? ?fests?"),
    ("course", "courses", r"(?:certification|certificate|value[- ]added|online) (?:courses?|programs?|programmes?)"),
    ("", "events", r"events?|happenings?|opportunit(?:y|ies)"),
)
_ASKS = re.compile(
    r"\b(?:any|upcoming|coming|next|this|today|tomorrow|week|weekend|month|list|show|what|which|when|are there|is there"
    r"|have|all|happening|going on|new|latest|current|now|give|tell|find|suggest|about|for|on|last date|deadlines?"
    r"|regist\w*|apply|link|venue|where)\b"
)
# What the rules say about events, and what one does alone, is in no mail.
_ELSEWHERE = re.compile(
    r"\b(?:od|on[- ]duty|attendance|duty leave|policy|polic(?:y|ies)|rules?|funds?|funding|reimburse\w*|marks?"
    r"|credits?|how (?:to|do|can|should)|procedure|permission|win|prepare|idea|ideas|project|organi[sz]e|conduct|host"
    r"|calendar)\b"
)
_STUDY = re.compile(
    r"\b(?:exams?|class(?:es)?|labs?|syllabus|credits?|pyqs?|papers?|teach|explain|units?|sem(?:ester)?|faculty|teachers?"
    r"|midterms?|quiz|assignments?|textbooks?|prerequisites?|elective)\b"
)
_PART = re.compile(
    r"\b(?:regist\w*|apply|last date|deadlines?|when|where|venue|details?|about|link|eligib\w*|who can|timings?"
    r"|time|date|more|join|participate|what is|tell me)\b"
)
_GENERIC = set(
    """hackathon hackathons workshop workshops talk talks seminar webinar competition contest event events fest course
    national international annual one two three day days week hour hours online offline session program programme
    learning machine data science computer engineering technology technologies department school student students campus
    amrita coimbatore series introduction advanced using based basics research innovation club community""".split()
)


def _named(text: str, events: list[tuple[Event, EventMail]]) -> tuple[Event, EventMail] | None:
    """The one event that the words of a message name."""
    said = set(re.findall(r"[a-z0-9]+", text))
    scored = []
    for pair in events:
        words = mail_service._words(pair[0].title)
        own = {word for word in words - _GENERIC if len(word) > 2 and not word.isdigit()}
        # "Haackforge" is one slip away.
        hit = {word for word in own if word in said or (len(word) > 5 and get_close_matches(word, said, 1, 0.87))}
        whole = " ".join(re.findall(r"[a-z0-9]+", pair[0].title.lower()))
        exact = len(whole.split()) > 1 and whole in " ".join(re.findall(r"[a-z0-9]+", text))
        if exact or (hit and (len(hit) >= 2 or (len(own) <= 2 and len(max(hit, key=len)) >= 5))):
            scored.append((exact, len(hit) / max(len(own), 1), pair))
    scored.sort(key=lambda item: item[:2], reverse=True)
    if not scored or (len(scored) > 1 and scored[0][:2] == scored[1][:2]):
        return None
    return scored[0][2]


# "Hackathon prize" and "team size" want one line of the mail, so the whole of it is shown.
_DETAIL = re.compile(
    r"\b(?:prizes?|prize money|rewards?|teams?|team ?size|members?|fees?|cost|price|link|venue|place|where|eligib\w*"
    r"|who can"
    r"|last date|deadline|how (?:to|do i|can i) (?:register|apply|join)|duration|how many|how long|how much"
    r"|certificates?"
    r"|theme|mode|online|offline|contact|organi[sz]ers?|organi[sz]ed by|details?|about|timings?)\b"
)
_ABOUT_IT = set(
    """a about all alone an and any apply are at be by can certificate certificates contact conducted conducting cost
    date dates day days deadline details detail do does duration eligibility eligible entry event fee fees for free from
    get give go happening hall have held how i in individual info information is it its join last link long many max
    maximum me member members min minimum mode more much need no of offline on one online or organised organiser
    organisers organized organizer organizers part participate participants people per person place prize prizes price
    register registered registration reward rewards say see show size solo start starts end ends still students take
    team teams tell that the their them there theme they this time timing timings to till until up venue we website
    what when where which who whom will with you""".split()
)


# The college's own festivals. The academic calendar is asked first, and then the mails and notices.
_FESTS = re.compile(r"\b(anokha|amritotsavam)\b")
_ITS_DATE = re.compile(
    r"\b(?:when|dates?|which (?:day|month)|what (?:day|month)|this year|starts?|begins?|held|happening|regist\w*)\b"
)


def festival(message: str) -> Found | None:
    """The festival has no date in the calendar, so nothing that reached this app names one."""
    text = " ".join(message.lower().split())
    if not (fest := _FESTS.search(text)) or not _ITS_DATE.search(text) or "hub" in text:
        return None
    return Found(
        missing=f"The academic calendar, the mails and the notices I have give no date for {fest[1].capitalize()}",
        choices=["Which events are coming up?"],
        final=True,
    )


async def asked_about(db: AsyncSession, message: str, previous: dict[str, Any] | None, today: date) -> Found | None:
    """ "Any hackathons this week?", "last date to register for ...", and the questions after them."""
    text = " ".join(message.lower().split())
    if len(text) > 250:
        return None
    before = previous if previous and previous.get("tool") == "event" else None
    kind = next(((name, plural) for name, plural, words in _KINDS if re.search(rf"\b(?:{words})\b", text)), None)
    short = len(text.split())
    if not kind and not (_PART.search(text) or _DETAIL.search(text)) and not before:
        return None
    rows = await db.execute(
        select(Event, EventMail)
        .join(EventMail, EventMail.id == Event.mail_id)
        .where(~Event.hidden, Event.current_until >= today - timedelta(30))
        .order_by(_next_day(), Event.title)
        .limit(200)
    )
    events = [row._tuple() for row in rows]
    detail = _PART.search(text) or _DETAIL.search(text)
    if (kind or detail) and not _STUDY.search(text) and (one := _named(text, events)):
        return _detail(*one, today)
    if before and before.get("event") and not kind and short <= 9 and detail:
        # "Where is the library" is about something else.
        if set(re.findall(r"[a-z]+", text)) <= _ABOUT_IT:
            if again := next((pair for pair in events if str(pair[0].id) == before["event"]), None):
                return _detail(*again, today)
    if kind and kind[0] and _DETAIL.search(text) and not _STUDY.search(text):
        ahead = [pair for pair in events if pair[0].kind == kind[0] and pair[0].current_until >= today]
        if len(ahead) == 1 and not re.search(r"\b(?:od|attendance|how many (?:hackathons|workshops|events))\b", text):
            return _detail(*ahead[0], today)
    if kind is None or _ELSEWHERE.search(text) or (_STUDY.search(text) and kind[0] != "course"):
        return None
    if not (before or short <= 3 or _ASKS.search(text)):
        return None
    if not events and not mail_service.configured():
        return None  # Nothing can be said about events here, so the documents are searched.
    return _list(kind, _window(text, today), [pair for pair in events if pair[0].current_until >= today])


async def dated(db: AsyncSession, phrase: str, today: date) -> tuple[str, date, time | None, Evidence] | None:
    """The event that a few words name, with the day it starts."""
    rows = await db.execute(
        select(Event, EventMail)
        .join(EventMail, EventMail.id == Event.mail_id)
        .where(~Event.hidden, Event.current_until >= today, Event.starts_on.is_not(None))
    )
    one = _named(phrase, [row._tuple() for row in rows])
    if one is None or one[0].starts_on is None:
        return None
    return one[0].title, one[0].starts_on, one[0].starts_at, _evidence(*one)


async def on_day(db: AsyncSession, day: date) -> tuple[list[str], list[Evidence]]:
    """The events of one day, as the lines of a list."""
    rows = await db.execute(
        select(Event, EventMail)
        .join(EventMail, EventMail.id == Event.mail_id)
        .where(~Event.hidden, or_(Event.starts_on <= day, Event.register_by == day), Event.current_until >= day)
        .order_by(_next_day(), Event.title)
        .limit(MOST_IN_CHAT)
    )
    lines, evidence = [], []
    for event, mail in rows:
        if _in(event, day, day):
            evidence.append(_evidence(event, mail))
            closes = event.register_by == day and not (event.starts_on and event.starts_on <= day)
            what = "last day to register" if closes else "event"
            place = f". Venue: {event.venue}" if event.venue and not closes else ""
            clock = f", {event.starts_at:%H:%M}" if event.starts_at and event.starts_on == day else ""
            lines.append(f"- **{event.title}**, {what}{clock}{place} [{len(evidence)}]")
    return lines, evidence


async def between(db: AsyncSession, starts: date, ends: date) -> tuple[list[str], list[Evidence]]:
    """The events and the last days to register in some days, as the lines of a list."""
    rows = await db.execute(
        select(Event, EventMail)
        .join(EventMail, EventMail.id == Event.mail_id)
        .where(~Event.hidden, Event.current_until >= starts, Event.kind != "announcement")
        .order_by(_next_day(), Event.title)
        .limit(MOST_IN_CHAT)
    )
    lines, evidence = [], []
    for event, mail in rows:
        # "This Friday" in a mail may well be in these days, so it can't be left out.
        if _in(event, starts, ends) or not (event.starts_on or event.register_by):
            evidence.append(_evidence(event, mail))
            place = f". Venue: {event.venue}" if event.venue else ""
            lines.append(f"- **{event.title}**: {_when(event, mail)}{place} [{len(evidence)}]")
    return lines, evidence


def _in(event: Event, starts: date, ends: date) -> bool:
    if event.register_by and starts <= event.register_by <= ends:
        return True
    return bool(event.starts_on and event.starts_on <= ends and (event.ends_on or event.starts_on) >= starts)


def _list(kind: tuple[str, str], window: tuple[date, date, str] | None, events: list[tuple[Event, EventMail]]) -> Found:
    name, plural = kind
    fitting = [pair for pair in events if not name or pair[0].kind == name]
    if not name:
        fitting = [pair for pair in fitting if pair[0].kind != "announcement"]
    said, other, others = "", "", list[tuple[Event, EventMail]]()
    if window:
        starts, ends, words = window
        said = f" {words}"
        inside = [pair for pair in fitting if _in(pair[0], starts, ends)]
        # "This Friday" in a mail may well be in these days, so it can't be left out.
        others = [pair for pair in fitting if not pair[0].starts_on and not pair[0].register_by]
        other = "Announced without an exact date:"
        if not inside and not others:
            others = [pair for pair in fitting if (pair[0].starts_on or pair[0].register_by or ends) > ends]
            other = "Coming up later:"
        fitting = inside
    noted = {"tool": "event"}
    if not fitting and not others:
        nothing = f"No {plural} are listed{said or ' right now'}. I know only the events whose mails reach this app"
        return Found(
            missing=nothing, choices=["Which events are coming up?"] if events else [], final=True, noted=noted
        )
    dated = fitting[:MOST_IN_CHAT]
    shown, evidence = dated + others[: MOST_IN_CHAT - len(dated)], []
    first = f"{plural[0].upper()}{plural[1:]}{said or ' coming up'}:" if dated else f"No {plural} are dated{said}."
    lines = [first, ""]
    for number, (event, mail) in enumerate(shown, 1):
        if number == len(dated) + 1:
            lines += [*([""] if dated else []), other, ""]
        evidence.append(_evidence(event, mail))
        lines.append(
            f"- **{event.title}**: {_when(event, mail)}{f'. Venue: {event.venue}' if event.venue else ''} [{number}]"
        )
    if (more := len(fitting) + len(others) - len(shown)) > 0:
        lines += ["", f"There are {more} more on the Events page."]
    if len(shown) == 1:
        noted["event"] = str(shown[0][0].id)
    choices = [f"Tell me about {event.title}" for event, _ in shown[:3] if len(event.title) < 80]
    return Found(evidence, direct="\n".join(lines), choices=choices, computed=True, noted=noted)


def _when(event: Event, mail: EventMail) -> str:
    parts = []
    if event.starts_on:
        clock = f", {event.starts_at:%H:%M}" if event.starts_at else ""
        until = f" to {_day(event.ends_on)}" if event.ends_on else ""
        parts.append(f"{_day(event.starts_on)}{clock}{until}")
    if event.register_by:
        parts.append(f"register by {_day(event.register_by)}")
    if not parts:
        sent = f"the mail of {_day(mail.received_at.astimezone(mail_service.INDIA).date())}"
        parts.append(f"{sent} says \u201c{event.when_text}\u201d" if event.when_text else f"{sent} gives no date")
    return ", ".join(parts)


def _evidence(event: Event, mail: EventMail) -> Evidence:
    facts = (
        ("When", _when(event, mail)),
        ("Venue", event.venue),
        ("Organised by", event.organiser),
        ("Who can take part", event.eligibility),
        ("About", event.summary),
        ("Link", event.link),
    )
    received = mail.received_at.astimezone(mail_service.INDIA)
    lines = [event.title, *(f"{name}: {value}" for name, value in facts if value), f"Mail of {_day(received.date())}"]
    address = f"{PAGE}?open={event.id}"
    return Evidence(event.id, f"Mail: {mail.subject}", 1, None, "\n".join(lines), address, live=True)


def _detail(event: Event, mail: EventMail, today: date) -> Found:
    lines = [f"**{event.title}** [1]", ""]
    if event.summary:
        lines += [event.summary, ""]
    if event.starts_on:
        clock = f", {event.starts_at:%H:%M}" if event.starts_at else ""
        until = f" to {_day(event.ends_on)}" if event.ends_on else ""
        lines.append(f"- **When:** {_day(event.starts_on)}{clock}{until}")
    if event.register_by:
        over = " (this day is over)" if event.register_by < today else ""
        lines.append(f"- **Register by:** {_day(event.register_by)}{over}")
    if not event.starts_on and not event.register_by:
        lines.append(f"- **When:** {_when(event, mail)}")
    facts = (("Venue", event.venue), ("Who can take part", event.eligibility), ("Organised by", event.organiser))
    lines += [f"- **{name}:** {value}" for name, value in facts if value]
    if event.link:
        lines.append(f"- **Link:** {event.link}")
    if event.starts_on and (event.ends_on or event.starts_on) < today:
        lines += ["", "This event is over."]
    lines += ["", "These details were read from a mail by a program, so check the mail before you rely on them."]
    noted = {"tool": "event", "event": str(event.id)}
    return Found([_evidence(event, mail)], direct="\n".join(lines), computed=True, noted=noted)
