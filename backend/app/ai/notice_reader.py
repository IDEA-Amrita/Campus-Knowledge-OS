"""Lets a language model read a notice, and keeps only what the text of the notice confirms."""

import asyncio
import re
from datetime import date, time
from typing import Any

import structlog

from app.ai.grounded_generator import _dates, _times
from app.ai.llm import LLMUnavailable, get_llm
from app.ai.prompts import NOTICE_READER, TAMIL
from app.schemas.notice import ExtractedFacts

log = structlog.get_logger()
MAX_CHARACTERS = 9000
READ_SECONDS = 35  # A notice has to reach the queue within a minute.
_WORD = re.compile(r"[a-z0-9]{3,}")


def _day(value: str | None, text: str) -> date | None:
    """A date the text prints, with the same year wherever it prints one."""
    try:
        day = date.fromisoformat(value or "")
    except ValueError:
        return None
    if (day.day, day.month) not in _dates(text) or str(day.year) not in text:
        return None
    return day


def _clock(value: str | None, text: str) -> time | None:
    found = re.fullmatch(r"(\d{1,2}):(\d{2})", value or "")
    if not found or int(found[1]) > 23 or int(found[2]) > 59:
        return None
    hour, minute = int(found[1]), int(found[2])
    printed = (hour % 12, minute) in _times(text) or (
        minute == 0 and re.search(rf"\b{(hour - 1) % 12 + 1}\s*(?:[.:]00)?\s*[ap]\.?\s?m", text, re.IGNORECASE)
    )
    return time(hour, minute) if printed else None


def _printed(value: str | None, text: str, share: float = 1.0) -> str | None:
    """A name or title, when the text holds its words."""
    words = set(_WORD.findall((value or "").lower()))
    held = set(_WORD.findall(text.lower()))
    return " ".join(value.split()) if value and words and len(words & held) >= share * len(words) else None


def _numbers(text: str) -> set[str]:
    return {number.lstrip("0") for number in re.findall(r"\d+", text)}


def grounded_text(written: str | None, source: str) -> str | None:
    """A summary, unless it holds a date, time or number that the source does not."""
    if not written:
        return None
    if _dates(written) - _dates(source) or _numbers(written) - _numbers(source):
        return None
    return " ".join(written.split())


def merge(facts: dict[str, Any], read: ExtractedFacts, text: str) -> dict[str, Any]:
    """Rules read tables and dates exactly, so theirs stay. The model fills in what they left open."""
    merged = dict(facts)
    merged["title"] = facts["title"] or _printed(read.title, text, 0.8)
    merged["issuing_authority"] = facts["issuing_authority"] or _printed(read.issuing_authority, text)
    merged["venue"] = facts["venue"] or _printed(read.venue, text)
    for name in ("issue_date", "effective_date"):
        merged[name] = facts[name] or _day(getattr(read, name), text)
    known = {action["deadline"] for action in facts["actions"]}
    actions = list(facts["actions"])
    for item in read.actions:
        deadline = _day(item.deadline, text)
        words = set(_WORD.findall(item.quote.lower()))
        quoted = words and len(words & set(_WORD.findall(text.lower()))) >= 0.85 * len(words)
        if not quoted or (item.deadline and deadline is None) or (deadline is None and len(actions) >= 12):
            continue
        described = grounded_text(item.description, text)
        if not described or (deadline and deadline in known):
            continue
        known.add(deadline)
        actions.append(
            {
                "action_description": described[:500],
                "deadline": deadline,
                "deadline_time": _clock(item.time, item.quote) if deadline else None,
                "page_number": None,
                "source_text": item.quote[:1000],
            }
        )
    merged["actions"] = actions
    closing = [action["deadline"] for action in actions if action["deadline"]]
    merged["expiry_date"] = max(filter(None, [*closing, _day(read.expiry_date, text)]), default=None)
    if merged["effective_date"] == merged["issue_date"]:
        merged["effective_date"] = None  # Nothing the date of the notice does not say already.
    if merged["effective_date"] and merged["expiry_date"] and merged["effective_date"] > merged["expiry_date"]:
        merged["effective_date"] = None
    roles = [role for role in ("student", "faculty") if role in {value.lower() for value in read.roles}]
    merged["audience_scope"] = {**facts["audience_scope"], "roles": roles or facts["audience_scope"]["roles"]}
    merged["plain_summary"] = grounded_text(read.plain_summary, text)
    return merged


async def read_with_model(facts: dict[str, Any], pages: list[str]) -> tuple[dict[str, Any], str]:
    """The facts and who read them: "model", or "rules" when no model was available in time."""
    text = "\n".join(pages)
    merged = None
    try:
        async with asyncio.timeout(READ_SECONDS):
            for _ in range(2):  # Again when the summary held something the notice does not say.
                read = await get_llm(patience=20).generate_json(
                    NOTICE_READER, f"NOTICE\n<<<\n{text[:MAX_CHARACTERS]}\n>>>", ExtractedFacts
                )
                again, merged = merged is not None, merged or merge(facts, read, text)
                if again:
                    merged["plain_summary"] = grounded_text(read.plain_summary, text)
                if merged["plain_summary"] or not read.plain_summary:
                    break
    except (LLMUnavailable, TimeoutError):
        if merged is None:
            log.warning("notice_read_by_rules")
            return facts, "rules"
    return merged or facts, "model"


async def in_tamil(text: str) -> str | None:
    """A Tamil explanation of approved text, or None when it can't be trusted."""
    written = await get_llm(patience=25, writer=True).generate_text(TAMIL, f"NOTICE\n<<<\n{text}\n>>>")
    written = written.strip()
    tamil = len(re.findall(r"[\u0b80-\u0bff]", written))
    if tamil < 40 or _numbers(written) - _numbers(text):
        log.warning("tamil_rejected", letters=tamil)
        return None
    return written[:4000]
