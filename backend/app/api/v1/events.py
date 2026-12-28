"""Events that came by mail. Everybody signed in can read them; the mailbox belongs to the platform administrator."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from app.api.deps import DB, PlatformAdmin, User
from app.schemas.event import EventDetail, EventKind, EventList, MailReport, SenderChoice
from app.services import event_service, mail_service

router = APIRouter(prefix="/events", tags=["events"])


@router.get("")
async def events(
    request: Request,
    db: DB,
    _: User,
    past: bool = False,
    kind: EventKind | None = None,
    q: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> EventList:
    return await event_service.listing(db, mail_service.today(), past, kind, q, limit, request.state.request_id)


@router.get("/mail")
async def mail_report(request: Request, db: DB, _: PlatformAdmin) -> MailReport:
    """When the mailbox was read last, what waits for a decision, and which senders are trusted."""
    return await mail_service.report(db, request.state.request_id)


@router.post("/mail/check", status_code=202)
async def check_mail(request: Request, db: DB, user: PlatformAdmin) -> MailReport:
    await mail_service.ask()
    return await mail_report(request, db, user)


@router.put("/mail/senders")
async def decide(body: SenderChoice, request: Request, db: DB, user: PlatformAdmin) -> MailReport:
    """Trusts a sender, or leaves it out. "@amrita.edu" stands for everybody there."""
    await mail_service.decide(db, request, user, body)
    return await mail_report(request, db, user)


@router.delete("/mail/senders/{address}")
async def forget(address: str, request: Request, db: DB, user: PlatformAdmin) -> MailReport:
    await mail_service.forget(db, request, user, address)
    return await mail_report(request, db, user)


@router.post("/mail/{mail_id}/publish")
async def publish(mail_id: UUID, request: Request, db: DB, user: PlatformAdmin) -> MailReport:
    await mail_service.settle(db, request, user, mail_id, publish=True)
    return await mail_report(request, db, user)


@router.delete("/mail/{mail_id}")
async def drop(mail_id: UUID, request: Request, db: DB, user: PlatformAdmin) -> MailReport:
    await mail_service.settle(db, request, user, mail_id, publish=False)
    return await mail_report(request, db, user)


@router.get("/{event_id}")
async def event(event_id: UUID, request: Request, db: DB, _: User) -> EventDetail:
    return await event_service.detail(db, event_id, request.state.request_id)


@router.delete("/{event_id}", status_code=204)
async def hide(event_id: UUID, request: Request, db: DB, user: PlatformAdmin) -> Response:
    """Takes an event off the page. The mail stays, so the audit log can still name it."""
    await event_service.hide(db, request, user, event_id)
    return Response(status_code=204)
