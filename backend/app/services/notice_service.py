"""Notices: publishing and correcting them, versions, the personal feed, reminders and the Tamil explanation."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import and_, case, delete, false, func, insert, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.ai import notice_reader
from app.ai.embeddings import get_embeddings
from app.ai.llm import LLMUnavailable
from app.core.exceptions import AppError
from app.models import Document, Notice, NoticeChunk, NoticeExtractedAction, StudentReminder
from app.processing.notices.metadata_extractor import applies_to, title_from_filename
from app.processing.notices.revision_detector import WINDOW_DAYS, Version, compare, differs, same_subject
from app.schemas.auth import CurrentUser
from app.schemas.notice import (
    ActionItem,
    Audience,
    HistoryItem,
    NoticeDetail,
    NoticeItem,
    NoticeLink,
    ReminderItem,
    ReminderRequest,
    ReviewItem,
    VerifyRequest,
)
from app.services import audit
from app.services.lookup_service import Found, evidence_from
from app.services.rbac import degree_code, manager_scope, reader_scope

INDIA = timezone(timedelta(hours=5, minutes=30))
Action = NoticeExtractedAction
STAFF = ["department_admin", "platform_admin"]
CURRENT_DAYS = 60
MISSING = AppError(404, "NOT_FOUND", "That notice doesn't exist or isn't for your account")


def today() -> date:
    return datetime.now(INDIA).date()


def _day(value: date) -> str:
    return f"{value.day} {value:%B %Y}"


def _until(action: NoticeExtractedAction) -> str:
    if action.deadline is None:
        return ""
    return _day(action.deadline) + (f", {action.deadline_time:%H:%M}" if action.deadline_time else "")


def facts_text(notice: Notice, actions: Sequence[NoticeExtractedAction]) -> str:
    """The confirmed facts of a notice in words, for search and for answers. Unconfirmed deadlines are left out."""
    lines = [f"Notice: {notice.title}"]
    if notice.reference_number:
        lines.append(f"Reference: {notice.reference_number}")
    if notice.issuing_authority:
        lines.append(f"Issued by: {notice.issuing_authority}")
    if notice.issue_date:
        lines.append(f"Issued on: {_day(notice.issue_date)}")
    if notice.effective_date:
        lines.append(f"In force from: {_day(notice.effective_date)}")
    if notice.venue:
        lines.append(f"Venue: {notice.venue}")
    lines += [
        f"{action.action_description} \u2013 last date {_until(action)}"
        if action.deadline
        else action.action_description
        for action in actions
        if action.deadline_verified
    ]
    return "\n".join(lines)


async def _actions(db: AsyncSession, notice_ids: Sequence[UUID]) -> dict[UUID, list[NoticeExtractedAction]]:
    rows = await db.scalars(
        select(Action)
        .where(Action.notice_id.in_(notice_ids))
        .order_by(Action.deadline.nulls_last(), Action.deadline_time.nulls_last(), Action.action_description)
        .execution_options(populate_existing=True)
    )
    found: dict[UUID, list[NoticeExtractedAction]] = {}
    for row in rows:
        found.setdefault(row.notice_id, []).append(row)
    return found


# --- Reading: what the worker stores -------------------------------------------------------------


async def store(db: AsyncSession, document: Document, facts: dict[str, Any], pages: list[str]) -> Notice:
    """Saves what was read and shows the notice to its readers. An administrator can take it back and correct it."""
    existing = await db.scalar(select(Notice).where(Notice.document_id == document.id).with_for_update())
    if existing and existing.status != "pending_verification":
        raise AppError(409, "CONFLICT", "This notice was already decided")
    values = {key: value for key, value in facts.items() if key not in ("actions", "title")}
    # A title given by a person is better than one read from the page.
    values["title"] = (document.title or facts["title"] or title_from_filename(document.filename))[:500]
    scope = dict(values["audience_scope"])
    if document.permitted_departments:
        scope["departments"] = document.permitted_departments
    values["audience_scope"] = Audience.model_validate(scope).model_dump()
    notice = existing or Notice(document_id=document.id, title=values["title"])
    for name, value in values.items():
        setattr(notice, name, value)
    db.add(notice)
    await db.flush()
    await db.execute(delete(Action).where(Action.notice_id == notice.id))
    if facts["actions"]:
        await db.execute(insert(Action), [{**action, "notice_id": notice.id} for action in facts["actions"]])
    await find_revision(db, notice, "\n".join(pages))
    await _publish(db, notice, document)
    return notice


async def _publish(db: AsyncSession, notice: Notice, document: Document) -> None:
    """Notices go live at once: the college checked its circulars, and only staff can add others.

    No person confirmed the dates that were read from it, so they stay marked as unconfirmed.
    """
    scope = Audience.model_validate(notice.audience_scope)
    document.permitted_departments = scope.departments or None
    # What was read from the page never opens a notice to roles its uploader left out.
    allowed = document.permitted_roles
    document.permitted_roles = [role for role in dict.fromkeys([*scope.roles, *STAFF]) if role in allowed] or allowed
    document.title = notice.title
    if earlier := await _earlier(db, notice, document):
        earlier.status, notice.supersedes_id = "superseded", earlier.id
    notice.status, notice.verified_at = "active", datetime.now(UTC)
    audit.record(db, None, "notice.published", None, "notice", notice.id, source=document.source_origin)
    await db.flush()


async def _earlier(db: AsyncSession, notice: Notice, document: Document) -> Notice | None:
    """The live notice that this one replaces."""
    query = select(Notice).join(Document, Document.id == Notice.document_id).where(Notice.status == "active")
    if document.source_origin == "intranet":
        # The same address holds one circular.
        if not document.source_url:
            return None
        query = query.where(Document.source_url == document.source_url, Notice.id != notice.id)
    else:
        # An upload replaces only an upload for the same readers, never a circular of the college.
        if not notice.revision_candidate_id:
            return None
        query = query.where(
            Notice.id == notice.revision_candidate_id,
            Document.source_origin != "intranet",
            Document.permitted_departments.is_not_distinct_from(document.permitted_departments),
        )
    query = query.order_by(Notice.created_at.desc()).limit(1).with_for_update(of=Notice)
    return await db.scalar(query)


def text_of(document: Document) -> str:
    return str(document.metadata_json.get("extraction", {}).get("text", ""))


async def _version(db: AsyncSession, notice: Notice, text: str) -> Version:
    rows = (await _actions(db, [notice.id])).get(notice.id, [])
    actions = [
        {"action_description": a.action_description, "deadline": a.deadline, "deadline_time": a.deadline_time}
        for a in rows
    ]
    return Version(
        notice.title,
        text,
        notice.issue_date,
        notice.effective_date,
        notice.expiry_date,
        notice.venue,
        notice.audience_scope,
        actions,
    )


async def find_revision(db: AsyncSession, notice: Notice, text: str) -> None:
    """Looks for an earlier version among the live notices of the last 180 days, and notes what changed."""
    notice.revision_candidate_id, notice.diff_summary = None, None
    issued = func.coalesce(Notice.issue_date, func.date(Notice.created_at))
    newest = notice.issue_date or today()
    similarity = func.similarity(Notice.title, notice.title)
    rows = await db.execute(
        select(Notice, Document, similarity)
        .join(Document, Document.id == Notice.document_id)
        .where(
            Notice.id != notice.id,
            Notice.status == "active",
            issued <= newest,
            issued >= newest - timedelta(days=WINDOW_DAYS),
        )
        .order_by(similarity.desc(), issued.desc())
        .limit(200)
    )
    new = await _version(db, notice, text)
    for old, document, alike in rows:
        if not same_subject(notice.title, old.title, alike):
            continue
        diff = compare(await _version(db, old, text_of(document)), new)
        if differs(diff):
            notice.revision_candidate_id = old.id
            notice.diff_summary = {**diff, "similarity": round(alike, 2)}
            return


# --- Corrections ---------------------------------------------------------------------------------


async def _managed(
    db: AsyncSession, user: CurrentUser, notice_id: UUID, *, lock: bool = False
) -> tuple[Notice, Document]:
    query = select(Notice, Document).join(Document, Document.id == Notice.document_id)
    query = query.where(Notice.id == notice_id, manager_scope(user))
    row = (await db.execute(query.with_for_update(of=Notice) if lock else query)).one_or_none()
    if row is None:
        raise AppError(404, "NOT_FOUND", "That notice doesn't exist or isn't yours to manage")
    return row[0], row[1]


async def review(db: AsyncSession, user: CurrentUser, notice_id: UUID, request_id: str) -> ReviewItem:
    notice, document = await _managed(db, user, notice_id)
    actions = (await _actions(db, [notice.id])).get(notice.id, [])
    candidate = await db.get(Notice, notice.revision_candidate_id) if notice.revision_candidate_id else None
    extraction = document.metadata_json.get("extraction", {})
    return ReviewItem(
        **_item(notice, actions, None).model_dump(),
        audience_scope=Audience.model_validate(notice.audience_scope),
        actions=[ActionItem.model_validate(action) for action in actions],
        page_count=document.page_count,
        source_url=document.source_url,
        rejection_reason=notice.rejection_reason,
        verified_at=notice.verified_at,
        read_by=extraction.get("read_by", "rules"),
        scanned=bool(extraction.get("ocr_pages")),
        unreadable_pages=extraction.get("unreadable_pages", []),
        candidate=_link(candidate),
        diff=notice.diff_summary,
        supersedes_id=notice.supersedes_id,
        department_locked=user.department_code if user.role != "platform_admin" else None,
        request_id=request_id,
    )


async def decide(db: AsyncSession, user: CurrentUser, notice_id: UUID, asked: VerifyRequest, request: Request) -> None:
    """Approve, reject or take back one notice. Everything below happens in one transaction."""
    # One decision at a time, so two administrators can't replace the same notice twice.
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext("notice-decisions"))))
    notice, document = await _managed(db, user, notice_id, lock=True)
    if asked.action == "reopen":
        await _reopen(db, notice)
    elif notice.status != "pending_verification":
        raise AppError(409, "CONFLICT", "This notice was already decided. Reload the page to see its state")
    elif asked.action == "reject":
        if not (asked.rejection_reason or "").strip():
            raise AppError(422, "VALIDATION_ERROR", "Say why the notice is rejected")
        notice.status, notice.rejection_reason = "rejected", (asked.rejection_reason or "").strip()
    else:
        await _approve(db, user, notice, document, asked)
    decided = {"approve": "notice.verified", "reject": "notice.rejected", "reopen": "notice.reopened"}[asked.action]
    changed = sorted(asked.corrections.model_fields_set) if asked.action == "approve" else []
    replaced = str(notice.supersedes_id) if asked.action == "approve" and notice.supersedes_id else None
    audit.record(db, request, decided, user.id, "notice", notice.id, corrected=changed, supersedes=replaced)
    await db.commit()


async def _reopen(db: AsyncSession, notice: Notice) -> None:
    if notice.status not in ("active", "rejected"):
        raise AppError(409, "CONFLICT", "Only an approved or rejected notice can be taken back")
    if notice.status == "active" and notice.supersedes_id:
        # The earlier version is the valid one again.
        await db.execute(update(Notice).where(Notice.id == notice.supersedes_id).values(status="active"))
    notice.status, notice.admin_verified, notice.tamil_summary = "pending_verification", False, None
    notice.supersedes_id = notice.rejection_reason = notice.verified_by = notice.verified_at = None
    await db.flush()
    document = await db.get_one(Document, notice.document_id)
    await find_revision(db, notice, text_of(document))


async def _approve(
    db: AsyncSession, user: CurrentUser, notice: Notice, document: Document, asked: VerifyRequest
) -> None:
    corrections = asked.corrections
    for name in corrections.model_fields_set - {"actions", "audience_scope"}:
        value = getattr(corrections, name)
        if name == "title" and not value:
            raise AppError(422, "VALIDATION_ERROR", "A notice needs a title")
        setattr(notice, name, value.strip() or None if isinstance(value, str) else value)
    if notice.effective_date and notice.expiry_date and notice.effective_date > notice.expiry_date:
        raise AppError(422, "VALIDATION_ERROR", "The notice would end before it starts")
    scope = corrections.audience_scope or Audience.model_validate(notice.audience_scope)
    if user.role != "platform_admin":
        # A department administrator speaks for one department only.
        scope = scope.model_copy(update={"departments": [user.department_code]})
    notice.audience_scope = scope.model_dump()
    document.permitted_departments = scope.departments or None
    document.permitted_roles = [*scope.roles, *STAFF]
    now = datetime.now(UTC)
    await _confirm_actions(db, user, notice, asked, now)
    if asked.supersedes_id:
        old = await db.scalar(
            select(Notice)
            .join(Document, Document.id == Notice.document_id)
            .where(Notice.id == asked.supersedes_id, manager_scope(user))
            .with_for_update(of=Notice)
        )
        if old is None or old.id == notice.id or old.status != "active":
            raise AppError(409, "CONFLICT", "The notice to replace isn't active any more. Reload and check again")
        old.status = "superseded"
        notice.supersedes_id = old.id
    else:
        # The administrator looked at the likely earlier version and decided that both apply.
        notice.revision_candidate_id, notice.diff_summary = None, None
    notice.status, notice.admin_verified = "active", True
    notice.verified_by, notice.verified_at, notice.tamil_summary = user.id, now, None
    document.title = notice.title
    await db.flush()
    await _index_facts(db, notice)
    await _recheck_waiting(db, notice)


async def _confirm_actions(
    db: AsyncSession, user: CurrentUser, notice: Notice, asked: VerifyRequest, now: datetime
) -> None:
    stored = {action.id: action for action in (await _actions(db, [notice.id])).get(notice.id, [])}
    confirmed = set(asked.verified_action_ids)
    if asked.corrections.actions is not None:
        sent = {item.id for item in asked.corrections.actions if item.id}
        if (sent | confirmed) - stored.keys():
            raise AppError(422, "VALIDATION_ERROR", "One of the actions doesn't belong to this notice")
        await db.execute(delete(Action).where(Action.notice_id == notice.id, Action.id.not_in(sent)))
        confirmed &= sent
        for item in asked.corrections.actions:
            if item.id:
                for name in ("action_description", "deadline", "deadline_time"):
                    setattr(stored[item.id], name, getattr(item, name))
            else:
                # Typed by the administrator, so there is nothing left to confirm.
                written = item.model_dump(exclude={"id"})
                made = {"deadline_verified": True, "verified_by": user.id, "verified_at": now}
                db.add(Action(notice_id=notice.id, **written, **made))
        await db.flush()
    elif confirmed - stored.keys():
        raise AppError(422, "VALIDATION_ERROR", "One of the actions doesn't belong to this notice")
    if confirmed:
        done = {"deadline_verified": True, "verified_by": user.id, "verified_at": now}
        await db.execute(update(Action).where(Action.id.in_(confirmed)).values(done))


async def _index_facts(db: AsyncSession, notice: Notice) -> None:
    """Puts the confirmed facts where search finds them."""
    text = facts_text(notice, (await _actions(db, [notice.id])).get(notice.id, []))
    vector = (await get_embeddings().embed_documents([text]))[0]
    is_facts = NoticeChunk.metadata_json["kind"].as_string() == "facts"
    await db.execute(delete(NoticeChunk).where(NoticeChunk.notice_id == notice.id, is_facts))
    shared = {"document_id": notice.document_id, "notice_id": notice.id, "page_number": 1}
    db.add(NoticeChunk(**shared, content=text, section="Notice", metadata_json={"kind": "facts"}, embedding=vector))
    await db.flush()


async def _recheck_waiting(db: AsyncSession, approved: Notice) -> None:
    """A newer version may have been read before the first one was approved."""
    rows = await db.execute(
        select(Notice, Document)
        .join(Document, Document.id == Notice.document_id)
        .where(Notice.status == "pending_verification", Notice.id != approved.id)
    )
    for waiting, document in rows.all():
        await find_revision(db, waiting, text_of(document))


# --- The feed --------------------------------------------------------------------------------------


def _link(notice: Notice | None) -> NoticeLink | None:
    return NoticeLink(id=notice.id, title=notice.title, issue_date=notice.issue_date) if notice else None


def _for(action: NoticeExtractedAction, user: CurrentUser) -> ActionItem:
    item = ActionItem.model_validate(action)
    text = f"{action.source_text or ''}" if " | " in (action.source_text or "") else action.action_description
    if user.role == "student":
        item.for_you = applies_to(text, degree_code(user), user.batch_year)
    return item


def _item(notice: Notice, actions: Sequence[NoticeExtractedAction], user: CurrentUser | None) -> NoticeItem:
    now = today()
    shown = [_for(action, user) if user else ActionItem.model_validate(action) for action in actions]
    ahead = [item for item in shown if item.deadline and item.deadline >= now and item.for_you is not False]
    # The line about the reader's own batch comes before one that is about everyone.
    ahead.sort(key=lambda item: (item.for_you is None, item.deadline))
    return NoticeItem(
        id=notice.id,
        document_id=notice.document_id,
        title=notice.title,
        reference_number=notice.reference_number,
        issuing_authority=notice.issuing_authority,
        issue_date=notice.issue_date,
        effective_date=notice.effective_date,
        expiry_date=notice.expiry_date,
        venue=notice.venue,
        plain_summary=notice.plain_summary,
        status=notice.status,
        closed=bool(notice.expiry_date and notice.expiry_date < now),
        updates_earlier=notice.supersedes_id is not None,
        next_action=ahead[0] if ahead else None,
    )


async def feed(
    db: AsyncSession, user: CurrentUser, *, view: str = "all", search: str = "", limit: int, offset: int = 0
) -> tuple[list[NoticeItem], int]:
    now = today()
    query = select(Notice).join(Document, Document.id == Notice.document_id).where(reader_scope(user))
    query = query.where(Document.doc_type == "notice")
    # A notice that names no last day, such as one about a talk, is old news after a while.
    ahead = select(NoticeExtractedAction.id).where(
        NoticeExtractedAction.notice_id == Notice.id, NoticeExtractedAction.deadline >= now
    )
    recent = func.coalesce(Notice.effective_date, Notice.issue_date) >= now - timedelta(CURRENT_DAYS)
    ended = or_(
        Notice.expiry_date < now,
        and_(Notice.expiry_date.is_(None), not_(func.coalesce(recent, false())), not_(ahead.exists())),
    )
    if view == "current":
        query = query.where(not_(func.coalesce(ended, false())))
    elif view == "past":
        query = query.where(ended)
    if search.strip():
        words = f"%{search.strip().replace('%', '').replace('_', ' ')}%"
        query = query.where(or_(Notice.title.ilike(words), Notice.plain_summary.ilike(words)))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = (case((ended, 1), else_=0), Notice.issue_date.desc().nulls_last(), Notice.created_at.desc(), Notice.id)
    rows = list(await db.scalars(query.order_by(*order).limit(limit).offset(offset)))
    actions = await _actions(db, [row.id for row in rows])
    return [_item(row, actions.get(row.id, []), user) for row in rows], total


async def listing(db: AsyncSession, user: CurrentUser) -> Found:
    """The current notices in words, made from the records alone."""
    items, total = await feed(db, user, view="current", limit=8)
    current = bool(items)
    if not items:
        items, total = await feed(db, user, limit=4)
    if not items:
        return Found(missing="There are no notices for you yet", final=True)
    rows = await db.execute(
        select(Notice, Document)
        .join(Document, Document.id == Notice.document_id)
        .where(Notice.id.in_([i.id for i in items]))
    )
    sources = {notice.id: (notice, document) for notice, document in rows}
    actions = await _actions(db, list(sources))
    evidence, lines = [], []
    for number, item in enumerate(items, 1):
        notice, document = sources[item.id]
        facts = facts_text(notice, actions.get(notice.id, []))
        ahead = item.next_action
        # A date that nobody confirmed is only told for an official circular, and says so.
        unsure = bool(ahead and not ahead.deadline_verified)
        if ahead and unsure and ahead.deadline:
            at = f", {ahead.deadline_time:%H:%M}" if ahead.deadline_time else ""
            facts += f"\n{ahead.action_description} \u2013 {_day(ahead.deadline)}{at}"
        evidence.append(evidence_from(document, 1, "Notice", facts))
        line = f"- **{item.title}**"
        if item.issue_date:
            line += f", issued {_day(item.issue_date)}"
        if ahead and ahead.deadline and not (unsure and notice.admin_verified):
            at = f", {ahead.deadline_time:%H:%M}" if ahead.deadline_time else ""
            line += f". Next date: {_day(ahead.deadline)}{at}"
            line += " (read automatically, see the circular)" if unsure else ""
        lines.append(f"{line} [{number}]")
    said = (
        "These notices are current for you:" if current else "No notice is open right now. These are the latest ones:"
    )
    if current and total > len(items):
        lines.append(f"\nThe Notices page shows all {total}.")
    return Found(evidence, direct=said + "\n\n" + "\n".join(lines), settled=True)


async def _latest(db: AsyncSession, user: CurrentUser, notice: Notice) -> Notice | None:
    """The live version that took this one's place, when the reader may open it."""
    current, seen = notice, {notice.id}
    while current.status == "superseded":
        following = await db.scalar(select(Notice).where(Notice.supersedes_id == current.id))
        if following is None or following.id in seen:
            return None
        seen.add(following.id)
        current = following
    readable = select(Document.id).where(Document.id == current.document_id, reader_scope(user))
    return current if current.id != notice.id and await db.scalar(readable) else None


async def _readable(db: AsyncSession, user: CurrentUser, notice_id: UUID) -> tuple[Notice, Document]:
    query = select(Notice, Document).join(Document, Document.id == Notice.document_id)
    scope = reader_scope(user, notices=("active", "superseded"))
    row = (await db.execute(query.where(Notice.id == notice_id, scope))).one_or_none()
    if row is None:
        raise MISSING
    return row[0], row[1]


async def detail(db: AsyncSession, user: CurrentUser, notice_id: UUID, language: str, request_id: str) -> NoticeDetail:
    notice, document = await _readable(db, user, notice_id)
    if notice.status == "superseded":
        # Its dates may be wrong now, so only the way to the newer version is shown.
        plain = _item(notice, [], user).model_copy(
            update={"plain_summary": None, "venue": None, "effective_date": None, "expiry_date": None}
        )
        newer = _link(await _latest(db, user, notice))
        return NoticeDetail(
            **plain.model_dump(), actions=[], page_count=None, source_url=None, replaced_by=newer, request_id=request_id
        )
    actions = (await _actions(db, [notice.id])).get(notice.id, [])
    if language == "ta" and notice.tamil_summary is None:
        try:
            written = await notice_reader.in_tamil(_verified_text(notice, actions, document))
        except LLMUnavailable:
            written = None
        if written is None:
            raise AppError(503, "ANSWERS_BUSY", "The Tamil explanation couldn't be made right now. Try again later")
        # Only while the same approved version is live.
        await db.execute(
            update(Notice)
            .where(Notice.id == notice.id, Notice.status == "active", Notice.verified_at == notice.verified_at)
            .values(tamil_summary=written)
        )
        await db.commit()
        await db.refresh(notice)
    earlier = await db.get(Notice, notice.supersedes_id) if notice.supersedes_id else None
    return NoticeDetail(
        **_item(notice, actions, user).model_dump(),
        actions=[_for(action, user) for action in actions],
        tamil_summary=notice.tamil_summary if language == "ta" else None,
        page_count=document.page_count,
        source_url=document.source_url,
        replaces=_link(earlier),
        request_id=request_id,
    )


def _verified_text(notice: Notice, actions: Sequence[NoticeExtractedAction], document: Document) -> str:
    summary = f"\n{notice.plain_summary}" if notice.plain_summary else ""
    return f"{facts_text(notice, actions)}{summary}\n\n{text_of(document)[:5000]}"


async def history(db: AsyncSession, user: CurrentUser, notice_id: UUID) -> list[HistoryItem]:
    """Every version, newest first."""
    notice, _ = await _managed(db, user, notice_id)
    seen = {notice.id}
    while newer := await db.scalar(select(Notice).where(Notice.supersedes_id == notice.id, Notice.id.not_in(seen))):
        notice = newer
        seen.add(notice.id)
    items: list[HistoryItem] = []
    current: Notice | None = notice
    seen = set()
    while current and current.id not in seen:
        seen.add(current.id)
        link = NoticeLink(id=current.id, title=current.title, issue_date=current.issue_date)
        changes = current.diff_summary if current.supersedes_id else None
        items.append(
            HistoryItem(**link.model_dump(), status=current.status, verified_at=current.verified_at, changes=changes)
        )
        current = await db.get(Notice, current.supersedes_id) if current.supersedes_id else None
    return items


# --- Reminders -------------------------------------------------------------------------------------


async def remind(
    db: AsyncSession, user: CurrentUser, notice_id: UUID, asked: ReminderRequest, request: Request
) -> UUID:
    notice, _ = await _readable(db, user, notice_id)
    if notice.status != "active":
        raise AppError(409, "CONFLICT", "This notice was replaced. Set the reminder on the newer version")
    if asked.remind_at <= datetime.now(UTC):
        raise AppError(422, "VALIDATION_ERROR", "Choose a time in the future")
    title = notice.title
    if asked.action_id:
        action = await db.get(Action, asked.action_id)
        if action is None or action.notice_id != notice.id:
            raise AppError(422, "VALIDATION_ERROR", "That action doesn't belong to this notice")
        title = action.action_description
    made = StudentReminder(
        user_id=user.id, notice_id=notice.id, action_id=asked.action_id, title=title[:255], remind_at=asked.remind_at
    )
    db.add(made)
    await db.flush()
    audit.record(db, request, "reminder.created", user.id, "notice", notice.id)
    await db.commit()
    return made.id


async def reminders(db: AsyncSession, user: CurrentUser) -> list[ReminderItem]:
    linked = aliased(Notice)
    rows = await db.execute(
        select(StudentReminder, linked, Action.deadline)
        .join(linked, linked.id == StudentReminder.notice_id)
        .outerjoin(Action, Action.id == StudentReminder.action_id)
        .where(StudentReminder.user_id == user.id, StudentReminder.status == "scheduled")
        .order_by(StudentReminder.remind_at, StudentReminder.id)
        .limit(200)
    )
    items = []
    for reminder, notice, deadline in rows.all():
        changed = notice.status != "active"
        items.append(
            ReminderItem(
                id=reminder.id,
                notice_id=reminder.notice_id,
                title=reminder.title,
                remind_at=reminder.remind_at,
                status=reminder.status,
                due=reminder.remind_at <= datetime.now(UTC),
                deadline=None if changed else deadline,
                notice_changed=changed,
                replaced_by=_link(await _latest(db, user, notice)) if changed else None,
            )
        )
    return items


async def change_reminder(db: AsyncSession, user: CurrentUser, reminder_id: UUID, status: str) -> None:
    mine = and_(StudentReminder.id == reminder_id, StudentReminder.user_id == user.id)
    changed = await db.scalar(update(StudentReminder).where(mine).values(status=status).returning(StudentReminder.id))
    if changed is None:
        raise AppError(404, "NOT_FOUND", "That reminder doesn't exist")
    await db.commit()
