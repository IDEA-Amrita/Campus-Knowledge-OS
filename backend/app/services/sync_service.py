"""Keeps the documents that came from the campus intranet up to date.

Every few hours the public pages are read again. New documents are added, changed ones replace the version we hold, and
ones the university took down are hidden. Circulars wait for an administrator, as always. An older version is never
deleted, only hidden, and it stays in use until the new one was read without problems.
"""

import asyncio
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

import httpx
import pymupdf
import structlog
from sqlalchemy import func, select, update

from app.connectors import papers
from app.connectors.base import PoliteClient, SourceGone, SourceItem, SourceUnavailable
from app.connectors.intranet import HOST, IntranetConnector, academic_year
from app.core.config import get_settings
from app.core.database import get_sessionmaker
from app.core.redis import get_redis
from app.models import Document
from app.services import audit
from app.services.document_service import add_document, enqueue, problem_with

log = structlog.get_logger()
REPORT, ASKED, RUNNING = "sync:report", "sync:asked", "sync:running"
PAGES, VISITED = "sync:pages", "sync:papers"
LOCK_SECONDS = 240
RETRY = timedelta(minutes=30)  # After the site could not be reached.
GONE_AFTER = 3  # Checks in a row without the document.
MOST_GONE = 0.1  # More than this at once means that the site has a problem, not that documents were taken down.
PAPERS_MINUTES = 20
SHOWN = 30
_FILE = re.compile(r"\.[a-z0-9]{2,5}$", re.IGNORECASE)
_MARKUP = re.compile(r"<(script|style)\b.*?</\1>|<!--.*?-->|<[^>]*>", re.IGNORECASE | re.DOTALL)
_CALENDAR = re.compile(r"/Academic-Calendar-AY-\d{4}-\d{4}\.pdf$", re.IGNORECASE)


@dataclass
class Report:
    """What the last check did, for the documents page."""

    state: str = "never"  # never, running, done or failed
    started: str | None = None
    finished: str | None = None
    problem: str | None = None
    checked: int = 0
    added: int = 0
    changed: int = 0
    removed: int = 0
    papers: int = 0
    # Titles with a reason: files that could not be read, and curricula that need a person.
    failed: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)


async def report() -> Report:
    saved = await get_redis().get(REPORT)
    return Report(**json.loads(saved)) if saved else Report()


async def _save(current: Report) -> None:
    shown = asdict(current)
    shown |= {"failed": current.failed[:SHOWN], "waiting": current.waiting[:SHOWN]}
    await get_redis().set(REPORT, json.dumps(shown))


async def ask() -> None:
    """Has the worker start a check within half a minute."""
    await get_redis().set(ASKED, "1", ex=3600)


def _is_due(last: Report, now: datetime, hours: int) -> bool:
    if last.started is None:
        return True
    wait = RETRY if last.state == "failed" else timedelta(hours=hours)
    return last.state == "running" or now - datetime.fromisoformat(last.started) >= wait


async def sync_if_due(_: dict[str, Any]) -> None:
    hours, redis = get_settings().intranet_sync_hours, get_redis()
    asked = await redis.get(ASKED)
    if not asked and not (hours and _is_due(await report(), datetime.now(UTC), hours)):
        return
    # The mark runs out by itself, so a stopped worker doesn't block the next check.
    if not await redis.set(RUNNING, "1", nx=True, ex=LOCK_SECONDS):
        return
    await redis.delete(ASKED)
    alive = asyncio.create_task(_keep_mark())
    try:
        await run()
    finally:
        alive.cancel()
        await redis.delete(RUNNING)


async def _keep_mark() -> None:
    while True:
        await asyncio.sleep(LOCK_SECONDS / 4)
        await get_redis().set(RUNNING, "1", ex=LOCK_SECONDS)


async def run(client: PoliteClient | None = None, today: date | None = None) -> Report:
    current = Report(state="running", started=datetime.now(UTC).isoformat())
    await _save(current)
    client = client or PoliteClient(HOST, max_bytes=get_settings().max_upload_mb * 1024 * 1024)
    try:
        async with client:
            await _intranet(client, current, today or date.today())
        if get_settings().papers_per_check:
            await _papers(current)
        current.state = "done"
    except SourceUnavailable as problem:
        current.state, current.problem = "failed", str(problem)
    except Exception:
        log.exception("sync_failed")
        current.state, current.problem = "failed", "The check stopped because of an error. See the worker log"
    current.finished = datetime.now(UTC).isoformat()
    await _save(current)
    log.info(
        "sync_finished", **{name: value for name, value in asdict(current).items() if isinstance(value, int | str)}
    )
    return current


@dataclass
class _Held:
    """The document we use for an address, and every version of it we have seen."""

    live: Document | None = None
    hashes: set[str] = field(default_factory=set)


async def _held(client: PoliteClient) -> dict[str, _Held]:
    found: dict[str, _Held] = {}
    async with get_sessionmaker()() as db:
        rows = await db.scalars(
            select(Document)
            .where(Document.source_url.is_not(None), Document.status != "discarded")
            .order_by(Document.created_at)
        )
        for document in rows:
            if url := client.resolve(document.source_url or ""):
                entry = found.setdefault(url, _Held())
                entry.hashes.add(document.sha256_hash)
                if document.status == "indexed" or entry.live is None:
                    entry.live = document
    return found


async def _intranet(client: PoliteClient, current: Report, today: date) -> None:
    connector = IntranetConnector(client, today)
    listed = {item.url: item for item in await connector.discover()}
    held = await _held(client)
    wanted = [item for item in listed.values() if item.url in held or item.category in connector.automatic]
    wanted += [item for item in listed.values() if item.category == "curricula" and item.url not in held]
    wanted += [_as_item(url, entry.live) for url, entry in held.items() if url not in listed and entry.live]
    gone: list[str] = []
    for item in wanted:
        entry = held.get(item.url, _Held())
        if item.category == "curricula" and item.url not in held and (reason := await _needs_a_person(item)):
            current.waiting.append(f"{item.title}: {reason}")
            continue
        try:
            if item.url not in listed and not _FILE.search(urlsplit(item.url).path):
                outcome = "unchanged"
                if await _differs(client, item.url):
                    current.waiting.append(f"{item.title}: the page changed, and our copy was prepared by hand")
            else:
                outcome = await _refresh(client, connector, item, entry)
        except SourceGone:
            outcome = "gone"
            gone.append(item.url)
        except SourceUnavailable as problem:
            outcome = "failed"
            current.failed.append(f"{item.title}: {problem}")
        current.checked += 1
        current.added += outcome == "added"
        current.changed += outcome == "changed"
        await _save(current)
    current.removed += await _retire_gone(held, gone)
    current.removed += await _retire_timetables(held, listed.values(), today)


def _as_item(url: str, document: Document) -> SourceItem:
    title = document.title or document.filename
    return SourceItem(url, title, document.doc_type, category=str(document.metadata_json.get("category") or "other"))


async def _needs_a_person(item: SourceItem) -> str | None:
    """A curriculum decides credits and prerequisites, so a new one is only added when its place is clear and free."""
    if not (item.department_code and item.regulation_year):
        return "the programme or the regulation year isn't clear"
    async with get_sessionmaker()() as db:
        taken = await db.scalar(
            select(func.count())
            .select_from(Document)
            .where(
                Document.doc_type == "curriculum",
                Document.status != "discarded",
                Document.metadata_json["department_code"].astext == item.department_code,
                Document.metadata_json["regulation_year"].astext == item.regulation_year,
            )
        )
    return f"there is already a {item.regulation_year} curriculum for {item.department_code}" if taken else None


async def _differs(client: PoliteClient, url: str) -> bool:
    """Pages outside the usual sections were prepared by hand, so a change is only reported. It stays reported until
    somebody adds the page again."""
    content = (await client.fetch(url)).content or b""
    text = _MARKUP.sub(" ", content.decode("utf-8", "replace"))
    digest = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
    redis = get_redis()
    first = json.loads(await redis.hget(PAGES, url) or "{}").get("seen")  # type: ignore[misc]
    if first is None:
        await redis.hset(PAGES, url, json.dumps({"seen": digest}))  # type: ignore[misc]
    return first not in (None, digest)


async def _refresh(client: PoliteClient, connector: IntranetConnector, item: SourceItem, entry: _Held) -> str:
    redis = get_redis()
    saved = json.loads(await redis.hget(PAGES, item.url) or "{}")  # type: ignore[misc]
    known = saved.get("hash") in entry.hashes or saved.get("same_as")
    fetched = await client.fetch(
        item.url,
        etag=saved.get("etag") if known else None,
        last_modified=saved.get("last_modified") if known else None,
    )
    outcome = "unchanged"
    if fetched.content is not None:
        content, suffix = _as_file(connector, item.url, fetched.content)
        digest = hashlib.sha256(content).hexdigest()
        saved = {"hash": digest, "etag": fetched.etag, "last_modified": fetched.last_modified}
        if digest not in entry.hashes:
            added = await _add(item, entry.live, content, suffix)
            outcome = "unchanged" if not added else "changed" if entry.live else "added"
            saved["same_as"] = not added
    saved.pop("missing", None)
    await redis.hset(PAGES, item.url, json.dumps(saved))  # type: ignore[misc]
    return outcome


def _as_file(connector: IntranetConnector, url: str, content: bytes) -> tuple[bytes, str]:
    """A PDF as published, a picture as a PDF of one page, or a web page as text."""
    path = urlsplit(url).path.lower()
    if path.endswith(".pdf"):
        if b"%PDF-" not in content[:1024]:
            raise SourceGone("The address no longer gives a PDF")  # The site answers so for a missing file.
        return content, ".pdf"
    if path.endswith((".jpg", ".jpeg", ".png")):
        try:
            with pymupdf.open(stream=content, filetype=path.rsplit(".", 1)[-1]) as picture:
                # Without fixed identifiers the same picture would look changed every time.
                return pymupdf.open("pdf", picture.convert_to_pdf()).tobytes(no_new_id=True), ".pdf"
        except (RuntimeError, ValueError) as problem:
            raise SourceUnavailable("The picture can't be read") from problem
    page = connector.page_text(content.decode("utf-8", "replace"))
    if not page.strip():
        raise SourceUnavailable("The page has no readable text")
    return page.encode(), ".txt"


async def _add(item: SourceItem, live: Document | None, content: bytes, suffix: str) -> bool:
    """False when the same file is already here under another address."""
    if problem := problem_with(content, suffix, item.doc_type):
        raise SourceUnavailable(problem)
    if live:
        # What an administrator set for the document stays true for its new version.
        metadata = {key: value for key, value in live.metadata_json.items() if key not in ("extraction", "replaces")}
        if live.doc_type != "notice":  # Both versions of a circular stay until a person decides.
            metadata["replaces"] = str(live.id)
        title, doc_type = live.title, live.doc_type
        roles, departments = live.permitted_roles, live.permitted_departments
    else:
        metadata = {"category": item.category, **item.details}
        if _CALENDAR.search(item.url):
            metadata["category"] = "academic_calendar"
        if item.department_code:
            metadata["department_code"] = item.department_code
        if item.regulation_year:
            metadata["regulation_year"] = item.regulation_year
        title, doc_type, roles, departments = item.title, item.doc_type, None, None
    async with get_sessionmaker()() as db:
        document_id, created = await add_document(
            db,
            content=content,
            filename=Path(unquote(urlsplit(item.url).path)).stem[:480] + suffix,
            doc_type=doc_type,
            title=title,
            source_url=item.url,
            metadata=metadata,
            permitted_roles=roles,
            permitted_departments=departments,
            origin="intranet",
        )
        if not created:
            # The university went back to an earlier version, which is still here but hidden.
            created = bool(
                await db.scalar(
                    update(Document)
                    .where(Document.id == document_id, Document.status == "discarded", Document.source_url == item.url)
                    .values(status="pending", error_message=None, metadata_json=metadata)
                    .returning(Document.id)
                )
            )
            await db.commit()
    if created:
        await enqueue(document_id)
    return created


async def _hide(documents: Iterable[Document], reason: str) -> int:
    ids: list[UUID] = [document.id for document in documents]
    async with get_sessionmaker()() as db:
        for key in ids:
            audit.record(db, None, "document.discarded", None, "document", key, reason=reason)
        await db.execute(update(Document).where(Document.id.in_(ids)).values(status="discarded"))
        await db.commit()
    return len(ids)


async def _retire_gone(held: dict[str, _Held], gone: list[str]) -> int:
    """Hides campus pages that were missing several times in a row. Curricula and circulars stay: older batches still
    follow the first, and a person decides about the second."""
    if len(gone) > max(5, MOST_GONE * len(held)):
        log.warning("sync_many_missing", count=len(gone))
        return 0
    redis, over = get_redis(), []
    for url in gone:
        saved = json.loads(await redis.hget(PAGES, url) or "{}")  # type: ignore[misc]
        saved["missing"] = saved.get("missing", 0) + 1
        await redis.hset(PAGES, url, json.dumps(saved))  # type: ignore[misc]
        live = held[url].live if url in held else None
        if live and live.doc_type == "campus" and saved["missing"] >= GONE_AFTER:
            over.append(live)
    return await _hide(over, "taken down from the intranet")


async def _retire_timetables(held: dict[str, _Held], listed: Iterable[SourceItem], today: date) -> int:
    """Last semester's timetables end once most of the new ones are published."""
    year = f"{academic_year(today)}-"
    new = {item.url for item in listed if item.category == "timetables"}
    if not all(str(item.details.get("academic_year", "")).startswith(year) for item in listed if item.url in new):
        return 0  # The form still offers an earlier year.
    ours = {
        url: entry.live
        for url, entry in held.items()
        if entry.live and entry.live.metadata_json.get("category") == "timetables"
    }
    if not new or 2 * len(new) < len(ours):
        return 0
    return await _hide([document for url, document in ours.items() if url not in new], "a newer timetable is out")


async def _papers(current: Report) -> None:
    """Question papers from the archive, which opens only on the campus network. A few at a time, because reading a
    scanned paper is heavy."""
    settings, redis = get_settings(), get_redis()
    async with get_sessionmaker()() as db:
        rows = await db.scalars(select(Document.metadata_json["file_url"].astext).where(Document.doc_type == "pyq"))
        have = {url for url in rows if url}
    visited: set[str] = set(await redis.smembers(VISITED))  # type: ignore[misc]
    before = set(visited)

    def collect() -> list[papers.Paper]:
        with httpx.Client(headers={"User-Agent": papers.AGENT}, timeout=30, follow_redirects=True) as client:
            archive = papers.Archive(papers.ARCHIVE, 1.5, client, minutes=PAPERS_MINUTES)
            found = papers.new_papers(archive, settings.papers_match, have, visited)
            return [paper for paper, _ in zip(found, range(settings.papers_per_check), strict=False)]

    try:
        found = await asyncio.to_thread(collect)
    except httpx.HTTPError:
        log.info("papers_unreachable")
        return
    for paper in found:
        async with get_sessionmaker()() as db:
            document_id, created = await add_document(
                db,
                content=paper.content,
                filename=paper.filename,
                doc_type="pyq",
                source_url=paper.address,
                metadata={"collection": paper.collection, "file_url": paper.file_url},
                origin="intranet",
            )
        if created:
            await enqueue(document_id)
            current.papers += 1
    if new := visited - before:
        await redis.sadd(VISITED, *new)  # type: ignore[misc]
