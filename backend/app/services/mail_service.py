"""Brings the mails about events into the app: fetched read-only, stored without personal parts, then read by a model.

Fetching and reading are apart, so a mail is safe in the database while every model is busy.
"""

import asyncio
import json
import re
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from fastapi import Request
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.event_reader import printed_days, read_events
from app.ai.llm import LLMUnavailable
from app.connectors import mailbox
from app.core.config import get_settings
from app.core.database import get_sessionmaker
from app.core.exceptions import AppError
from app.core.redis import get_redis
from app.models import Event, EventMail, MailSender
from app.processing.common.mail import Mail, read_mail
from app.processing.common.pdf_reader import extract_document
from app.schemas.auth import CurrentUser
from app.schemas.event import HeldMail, MailReport, SenderChoice, SenderItem
from app.services import audit

log = structlog.get_logger()
INDIA = timezone(timedelta(hours=5, minutes=30))
SEEN, REPORT, ASKED, RUNNING = "mail:seen", "mail:report", "mail:asked", "mail:running"
LOCK_SECONDS = 600
READ_AT_ONCE = 4  # The free models are for the readers of the app first.
MOST_TRIES = 5
QUIET_DAYS = 5
MOST_HELD = 100
FILE_PAGES = 3
EARLIER, LONGEST_BODY = "The mail before this one:", 24_000
UNKNOWN, UNPROVEN = "New sender", "The sender could not be proven"
_CHANGED = re.compile(
    r"\b(?:postponed?|prepon\w+|resched\w+|extend\w*|extension|revised|new date|changed?|shifted)\b", re.I
)
_COMMON = set(
    "the a an of on in for and to at with by 2025 2026 2027 2028 invitation reminder last date register".split()
)


def configured() -> bool:
    settings = get_settings()
    return bool(settings.events_mail_user and settings.events_mail_password.get_secret_value())


# --- Fetching ---------------------------------------------------------------------------------------


async def check_mail(_: dict[str, Any]) -> None:
    """Runs every half minute in the worker, and looks into the mailbox when that is due."""
    if not configured():
        return
    redis = get_redis()
    report = json.loads(await redis.get(REPORT) or "{}")
    wait = timedelta(minutes=get_settings().events_mail_minutes)
    due = not report.get("checked") or datetime.now(UTC) - datetime.fromisoformat(report["checked"]) >= wait
    asked = await redis.get(ASKED)
    if not await redis.set(RUNNING, "1", nx=True, ex=LOCK_SECONDS):
        return
    try:
        if due or asked:
            await redis.delete(ASKED)
            await collect()
        await read_waiting()
    finally:
        await redis.delete(RUNNING)


async def collect() -> None:
    settings, redis = get_settings(), get_redis()
    saved = json.loads(await redis.get(SEEN) or "null")
    report: dict[str, Any] = {"checked": datetime.now(UTC).isoformat(), "problem": None}
    try:
        found = await asyncio.to_thread(
            mailbox.fetch,
            settings.events_mail_host,
            settings.events_mail_user,
            # Google shows its app passwords in four groups.
            settings.events_mail_password.get_secret_value().replace(" ", ""),
            (saved[0], saved[1]) if saved else None,
            datetime.now(INDIA).date(),
        )
    except mailbox.MailboxProblem as problem:
        log.warning("mailbox_failed", problem=str(problem))
        await redis.set(REPORT, json.dumps({**report, "problem": str(problem)}))
        return
    failed = 0
    for raw in found.messages:
        try:
            mail = await asyncio.to_thread(read_mail, raw, settings.events_mail_checked_by, _file_text)
        except Exception as problem:  # One broken mail must not hold up the ones after it.
            failed += 1
            log.warning("mail_unreadable", error=type(problem).__name__)
            continue
        async with get_sessionmaker()() as db:
            await store(db, mail)
    # Only now, so mails are fetched again after a crash. They are stored once all the same.
    await redis.set(SEEN, json.dumps([found.validity, found.last]))
    await redis.set(REPORT, json.dumps(report))
    if found.messages:
        log.info("mails_fetched", count=len(found.messages), failed=failed, too_large=found.too_large)


def _file_text(path: Path, kind: str) -> str:
    try:
        return "\n".join(extract_document(path, kind, ocr_max_pages=FILE_PAGES).pages[:FILE_PAGES])
    except Exception:
        return ""  # A picture without text, or a damaged file. The mail itself still counts.


async def store(db: AsyncSession, mail: Mail) -> None:
    status, reason = "new", None
    trusted = await _choice(db, mail.sender)
    if mail.personal or trusted is False:
        status, reason = "skipped", "personal" if mail.personal else "sender left out"
    elif trusted is None or not mail.proven:
        status, reason = "held", UNPROVEN if not mail.proven else UNKNOWN
        waiting = await db.scalar(select(func.count()).select_from(EventMail).where(EventMail.status == "held"))
        if (waiting or 0) >= MOST_HELD:
            return
    keeps = status != "skipped"
    await db.execute(
        insert(EventMail)
        .values(
            message_key=mail.key,
            sender=mail.sender if keeps else "",
            subject=mail.subject if keeps else "",
            body=mail.body if keeps else "",
            received_at=mail.received,
            status=status,
            reason=reason,
        )
        .on_conflict_do_nothing(index_elements=["message_key"])
    )
    await db.commit()


async def _choice(db: AsyncSession, sender: str) -> bool | None:
    """What was decided about an address. A choice for a whole domain, "@amrita.edu", counts when there is no other."""
    domain = sender[sender.rfind("@") :]
    rows = {row.address: row.trusted for row in await db.scalars(select(MailSender).where(_is_sender(sender, domain)))}
    return rows.get(sender, rows.get(domain))


def _is_sender(sender: str, domain: str) -> Any:
    return or_(MailSender.address == sender, MailSender.address == domain)


# --- Reading ----------------------------------------------------------------------------------------


async def read_waiting() -> int:
    """Has the model read the next mails. Those stay when no model is free."""
    done = 0
    for _ in range(READ_AT_ONCE):
        async with get_sessionmaker()() as db:
            mail = await db.scalar(
                select(EventMail).where(EventMail.status == "new").order_by(EventMail.received_at).limit(1)
            )
            if mail is None:
                return done
            try:
                events = await read_events(mail.subject, mail.body, mail.received_at.astimezone(INDIA))
            except LLMUnavailable:
                return done
            except Exception as problem:
                mail.tries += 1
                log.warning("mail_not_understood", error=type(problem).__name__, tries=mail.tries)
                if mail.tries >= MOST_TRIES:
                    _empty(mail, "could not be read")
                await db.commit()
                return done
            if not events:
                _empty(mail, "personal" if events is None else "no event")
            else:
                mail.status = "read"
                for facts in events:
                    await _publish(db, mail, facts)
            await db.commit()
            done += 1
    return done


def _empty(mail: EventMail, reason: str) -> None:
    """Nothing for everyone, so its text is not kept."""
    mail.status, mail.reason, mail.subject, mail.body, mail.sender = "skipped", reason, "", "", ""


async def _publish(db: AsyncSession, mail: EventMail, facts: dict[str, Any]) -> None:
    """Adds the event, or brings the one up to date that an earlier mail told."""
    today = mail.received_at.astimezone(INDIA).date()
    known = await db.scalars(
        select(Event).where(Event.current_until >= today - timedelta(7)).order_by(Event.created_at.desc()).limit(300)
    )
    for event in known:
        if event.mail_id != mail.id and _same(event, facts, mail.subject):
            for name, value in facts.items():
                # The first mail says what it is about, unless that text holds days that may have changed.
                old = event.title if name == "title" else event.summary if name == "summary" else None
                if value is not None and name != "current_until" and not (old and not printed_days(old)):
                    setattr(event, name, value)
            if event.ends_on and event.starts_on and event.ends_on < event.starts_on:
                event.ends_on = None
            days = [day for day in (event.starts_on, event.ends_on, event.register_by) if day]
            event.current_until = max(days, default=facts["current_until"])
            event.when_text = None if days else event.when_text
            before = await db.get_one(EventMail, event.mail_id)
            mail.body = f"{mail.body}\n\n{EARLIER}\n{before.body}"[:LONGEST_BODY]
            event.mail_id = mail.id
            return
    db.add(Event(mail_id=mail.id, **facts))
    await db.flush()


def _words(title: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", title.lower())) - _COMMON


def _same(event: Event, facts: dict[str, Any], subject: str) -> bool:
    """A reminder or a change of an event, not the next one of a series."""
    one, two = _words(event.title), _words(facts["title"])
    if not one or not two or len(one & two) / len(one | two) < 0.7:
        return False
    if event.starts_on == facts["starts_on"] or event.starts_on is None or facts["starts_on"] is None:
        return True
    return bool(_CHANGED.search(subject))


# --- For the administrator --------------------------------------------------------------------------


async def report(db: AsyncSession, request_id: str) -> MailReport:
    saved = json.loads(await get_redis().get(REPORT) or "{}")
    last = await db.scalar(select(func.max(EventMail.created_at)))
    quiet = (datetime.now(UTC) - last).days if last else None
    waiting = await db.scalar(select(func.count()).select_from(EventMail).where(EventMail.status == "new"))
    published = await db.scalar(select(func.count()).select_from(Event).where(~Event.hidden))
    held = await db.scalars(
        select(EventMail).where(EventMail.status == "held").order_by(EventMail.received_at.desc()).limit(MOST_HELD)
    )
    senders = await db.scalars(select(MailSender).order_by(MailSender.trusted.desc(), MailSender.address))
    return MailReport(
        configured=configured(),
        checked=saved.get("checked"),
        problem=saved.get("problem"),
        last_mail=last,
        quiet_days=quiet if quiet is not None and quiet >= QUIET_DAYS else None,
        waiting=waiting or 0,
        published=published or 0,
        held=[HeldMail.model_validate(mail) for mail in held],
        senders=[SenderItem.model_validate(sender) for sender in senders],
        request_id=request_id,
    )


async def ask() -> None:
    if not configured():
        raise AppError(409, "CONFLICT", "No mailbox is set up yet. The README says how")
    await get_redis().set(ASKED, "1", ex=3600)


async def decide(db: AsyncSession, request: Request, user: CurrentUser, choice: SenderChoice) -> None:
    """Trusts a sender or leaves it out, for the mails that wait and for all that come."""
    address = choice.address.strip().lower()
    if choice.trusted and address.startswith("@") and address[1:] in PUBLIC:
        raise AppError(
            422, "VALIDATION_ERROR", "Anybody can get an address there, so the whole service can't be trusted"
        )
    values = {"trusted": choice.trusted, "decided_by": user.id, "decided_at": datetime.now(UTC)}
    await db.execute(
        insert(MailSender)
        .values(address=address, **values)
        .on_conflict_do_update(index_elements=["address"], set_=values)
    )
    mine = EventMail.sender.endswith(address, autoescape=True) if address[0] == "@" else EventMail.sender == address
    waiting = update(EventMail).where(EventMail.status == "held", mine)
    if choice.trusted:
        # A mail that somebody only wrote this name on stays where it is.
        await db.execute(waiting.where(EventMail.reason != UNPROVEN).values(status="new", reason=None))
    else:
        await db.execute(waiting.values(status="skipped", reason="sender left out", subject="", body="", sender=""))
    audit.record(db, request, "mail_sender.decided", user.id, address=address, trusted=choice.trusted)
    await db.commit()


PUBLIC = {
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "yahoo.com",
    "yahoo.co.in",
    "icloud.com",
}


async def forget(db: AsyncSession, request: Request, user: CurrentUser, address: str) -> None:
    gone = await db.execute(delete(MailSender).where(MailSender.address == address.strip().lower()))
    if not gone.rowcount:  # type: ignore[attr-defined]
        raise AppError(404, "NOT_FOUND", "This sender isn't in the list")
    audit.record(db, request, "mail_sender.forgotten", user.id, address=address.strip().lower())
    await db.commit()


async def settle(db: AsyncSession, request: Request, user: CurrentUser, mail_id: UUID, publish: bool) -> None:
    """One held mail alone: published this once, or dropped."""
    mail = await db.scalar(select(EventMail).where(EventMail.id == mail_id, EventMail.status == "held"))
    if mail is None:
        raise AppError(404, "NOT_FOUND", "This mail isn't waiting any more")
    if publish:
        mail.status, mail.reason = "new", None
    else:
        _empty(mail, "dropped")
    audit.record(db, request, "event_mail.settled", user.id, "event_mail", mail_id, published=publish)
    await db.commit()


def today() -> date:
    return datetime.now(INDIA).date()
