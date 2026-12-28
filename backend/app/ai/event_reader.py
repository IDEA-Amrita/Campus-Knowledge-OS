"""Lets a language model read a mail about events, and keeps only what the text of the mail confirms."""

import re
from datetime import date, datetime, time, timedelta
from typing import Any

from app.ai.grounded_generator import _MONTHS, _dates
from app.ai.llm import get_llm
from app.ai.notice_reader import _clock, _printed, grounded_text
from app.ai.prompts import EVENT_READER
from app.models.event import EVENT_KINDS
from app.schemas.event import ExtractedEvent, ExtractedMail

MAX_CHARACTERS = 8000
MOST_EVENTS = 8
UNDATED_DAYS = 21  # So long a mail without any date stays current.
SOON_DAYS = 8  # And one that says "this Friday".
LONGEST_AHEAD = 400
_MONTH = r"(jan|feb|mar(?!k)|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DAYS_AFTER_MONTH = re.compile(
    rf"\b{_MONTH}\.?\s+((?:\d{{1,2}}(?:st|nd|rd|th)?(?:\s*(?:,|and|&|to|[-\u2013])\s*)?)+)", re.I
)
_HYPHENED = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*[-/,.']\s*{_MONTH}\b", re.I)
_LINK = re.compile(r"^Link (\d+): .*?(https?://\S+)$", re.M)


def printed_days(text: str) -> set[tuple[int, int]]:
    found = _dates(text)
    for month, days in _DAYS_AFTER_MONTH.findall(text):
        found |= {(int(day), _MONTHS.index(month.lower()) + 1) for day in re.findall(r"\d{1,2}", days)}
    return found | {(int(day), _MONTHS.index(month.lower()) + 1) for day, month in _HYPHENED.findall(text)}


def _day(value: str | None, text: str, sent: date) -> date | None:
    """A day whose date the mail prints. Mails often leave out the year, and then it is the closest one ahead."""
    try:
        day = date.fromisoformat(value or "")
    except ValueError:
        return None
    if (day.day, day.month) not in printed_days(text):
        return None
    if str(day.year) not in text and not re.search(rf"\d\s?[./-]\s?{day.year % 100:02d}\b", text):
        years = (sent.year - 1, sent.year, sent.year + 1)
        near = [when for year in years if (when := _on(year, day.month, day.day)) and when >= sent - timedelta(30)]
        day = min(near, default=day)
    return day if sent - timedelta(60) <= day <= sent + timedelta(LONGEST_AHEAD) else None


def _on(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _exact(value: str | None, text: str) -> str | None:
    """Words the mail holds one after the other."""
    said = " ".join((value or "").split())
    return said if said and said.lower() in " ".join(text.split()).lower() else None


def checked(read: ExtractedEvent, subject: str, body: str, sent: date) -> dict[str, Any] | None:
    """The fields of an event as far as the mail states them."""
    text = f"{subject}\n{body}"
    title = _printed(read.title, text, 0.8) or None
    if title is None:
        return None
    starts, ends = _day(read.starts_on, text, sent), _day(read.ends_on, text, sent)
    register = _day(read.register_by, text, sent)
    if ends and (starts is None or ends < starts):
        starts, ends = starts or ends, None
    if register and ends and register > ends:
        register = None
    dated = [day for day in (starts, ends, register) if day]
    at: time | None = _clock(read.starts_at, text) if starts else None
    links = {int(number): url for number, url in _LINK.findall(body)}
    # A day the reader has to work out is shown in the words of the mail.
    when = None if dated else _exact(read.when_text, text)
    return {
        "kind": read.kind if read.kind in EVENT_KINDS else "other",
        "title": title[:300],
        "summary": (grounded_text(read.summary, text) or "")[:1200] or None,
        "starts_on": starts,
        "ends_on": ends if ends != starts else None,
        "starts_at": at,
        "register_by": register,
        "when_text": when[:200] if when else None,
        "venue": (_printed(read.venue, text) or "")[:200] or None,
        "organiser": (_printed(read.organiser, text) or "")[:200] or None,
        "eligibility": (_printed(read.eligibility, text, 0.9) or "")[:300] or None,
        "link": links.get(read.link or 0),
        "current_until": max(dated, default=sent + timedelta(SOON_DAYS if when else UNDATED_DAYS)),
    }


async def read_events(subject: str, body: str, received: datetime) -> list[dict[str, Any]] | None:
    """The events of a mail, or None when it is about single people. Raises LLMUnavailable when no model can read it."""
    sent = received.date()
    # The links stand at the end and must not be cut off.
    links = "\n".join(found[0] for found in _LINK.finditer(body))[:2500]
    told = (
        f"MAIL\nSent on {sent:%A}, {sent.isoformat()}\nSubject: {subject}\n<<<\n{body[:MAX_CHARACTERS]}\n{links}\n>>>"
    )
    read = await get_llm(patience=20).generate_json(EVENT_READER, told, ExtractedMail)
    if read.personal:
        return None
    events = [checked(item, subject, body, sent) for item in read.events[:MOST_EVENTS]]
    return [event for event in events if event]
