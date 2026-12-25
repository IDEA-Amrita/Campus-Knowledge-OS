"""Discover, import, and refresh documents from institutional sources."""
import asyncio
import hashlib
import json
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
import tempfile
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid4

from redis import Redis
from rq import Queue
import pymupdf
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import CONNECTORS, SourceItem, SourceUnavailable
from app.connectors.base import PoliteClient
from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.services.document_storage import DocumentStorage
from app.services.registration import DuplicateDocument, NewDocument, register_document

logger = logging.getLogger("campus_os.sources")
QUEUE_NAME = "campus-os-sources"
# A full walk makes several hundred requests, one second apart.
SYNC_TIMEOUT_SECONDS = 3 * 3600
STALE_AFTER = timedelta(hours=4)
# Content served without a sign-in is published to everyone, signed in or not.
EVERYONE = ["public", "student", "faculty", "department_admin", "platform_admin"]


def open_client(key: str) -> PoliteClient:
    return PoliteClient(CONNECTORS[key].host, max_bytes=get_settings().max_upload_bytes)


async def _record_items(session: AsyncSession, key: str, items: list[SourceItem]) -> None:
    for item in items:
        await session.execute(text("""
            INSERT INTO source_items(id,source_key,url,title,doc_type,published_on,department_code,regulation_year,category,details)
            VALUES(:id,:key,:url,:title,:doc_type,:published,:department,:regulation,:category,CAST(:details AS jsonb))
            ON CONFLICT(source_key,url) DO UPDATE SET title=EXCLUDED.title,published_on=EXCLUDED.published_on,last_seen_at=now(),
              category=EXCLUDED.category,details=EXCLUDED.details,
              department_code=COALESCE(source_items.department_code,EXCLUDED.department_code),
              regulation_year=COALESCE(source_items.regulation_year,EXCLUDED.regulation_year),
              doc_type=CASE WHEN source_items.state='imported' THEN source_items.doc_type ELSE EXCLUDED.doc_type END
        """), {"id": uuid4(), "key": key, "url": item.url, "title": item.title, "doc_type": item.doc_type,
               "published": item.published_on, "department": item.department_code, "regulation": item.regulation_year,
               "category": item.category, "details": json.dumps(item.details)})
    await session.commit()


async def import_item(client: PoliteClient, item_id: UUID, *, user_id: UUID | None = None) -> str:
    """Fetch one item. Returns imported, unchanged, or failed; safe to repeat."""
    async with SessionLocal() as session:
        item = (await session.execute(text("SELECT * FROM source_items WHERE id=:id FOR UPDATE"), {"id": item_id})).mappings().one()
        known = item["state"] == "imported"
        try:
            fetched = await client.fetch(item["url"], etag=item["etag"] if known else None,
                                         last_modified=item["last_modified"] if known else None)
            content, suffix = _as_document(item, fetched.content) if fetched.content else (None, "")
            digest = hashlib.sha256(content).hexdigest() if content else None
            if known and digest in {None, item["content_hash"]}:
                await session.execute(text("UPDATE source_items SET fetched_at=now(),error=NULL WHERE id=:id"), {"id": item_id})
                await session.commit()
                return "unchanged"
            if not content:
                raise SourceUnavailable("The source returned an empty file")
            document_id = await _register(session, item, content, suffix, digest, user_id)
        except SourceUnavailable as exc:
            await session.rollback()
            # A document that was already imported stays available.
            await session.execute(text("UPDATE source_items SET state=CASE WHEN state='imported' THEN state ELSE 'failed' END,error=:error WHERE id=:id"),
                                  {"id": item_id, "error": str(exc)})
            await session.commit()
            return "failed"
        if item["document_id"] and item["document_id"] != document_id and item["doc_type"] != "notice":
            # Notices keep both versions for review; other material is simply replaced.
            # An identical file listed elsewhere, or uploaded by a person, keeps its document.
            await session.execute(text("""
                UPDATE documents SET status='discarded',updated_at=now() WHERE id=:id AND metadata->'source'->>'url'=:url
            """), {"id": item["document_id"], "url": item["url"]})
        await session.execute(text("""
            UPDATE source_items SET state='imported',error=NULL,document_id=:document,content_hash=:hash,etag=:etag,
              last_modified=:modified,fetched_at=now() WHERE id=:id
        """), {"id": item_id, "document": document_id, "hash": digest, "etag": fetched.etag, "modified": fetched.last_modified})
        await session.commit()
        return "imported"


def _as_document(item, content: bytes) -> tuple[bytes, str]:
    """A PDF as published, a picture as a one-page PDF, or a web page as text."""
    path = urlsplit(item["url"]).path.lower()
    if path.endswith(".pdf"):
        if b"%PDF-" not in content[:1024]:
            raise SourceUnavailable("The source did not return a PDF file")
        return content, ".pdf"
    if path.endswith((".jpg", ".jpeg", ".png")):
        try:
            with pymupdf.open(stream=content, filetype=path.rsplit(".", 1)[-1]) as picture:
                # Without fixed identifiers the same picture would look changed on every sync.
                return pymupdf.open("pdf", picture.convert_to_pdf()).tobytes(no_new_id=True), ".pdf"
        except (RuntimeError, ValueError) as exc:
            raise SourceUnavailable("The source did not return a readable picture") from exc
    page = CONNECTORS[item["source_key"]].page_text(content.decode("utf-8", "replace"))
    if not page.strip():
        raise SourceUnavailable("The page no longer has readable text")
    return page.encode(), ".txt"


async def _register(session: AsyncSession, item, content: bytes, suffix: str, digest: str, user_id: UUID | None) -> UUID:
    storage = DocumentStorage(get_settings())
    if storage.staging_directory is not None:
        storage.staging_directory.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".source-", suffix=suffix, dir=storage.staging_directory)
    with os.fdopen(descriptor, "wb") as staged:
        staged.write(content)
    metadata = {**item["details"], "title": item["title"], "category": item["category"], "source": {
        "key": item["source_key"], "url": item["url"], "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "published_on": item["published_on"].isoformat() if item["published_on"] else None}}
    for field in ("department_code", "regulation_year"):
        if item[field]:
            metadata[field] = item[field]
    filename = Path(unquote(urlsplit(item["url"]).path)).stem[:480] + suffix
    try:
        document_id, _ = await register_document(session, storage, NewDocument(
            staged_path=Path(name), sha256=digest, size=len(content), filename=filename,
            content_type="application/pdf" if suffix == ".pdf" else "text/plain",
            doc_type=item["doc_type"], metadata=metadata, permitted_roles=EVERYONE, permitted_departments=None,
            uploaded_by=user_id))
        return document_id
    except DuplicateDocument as duplicate:
        return duplicate.document_id


async def _retire_timetables(session: AsyncSession, key: str, listed: list[str]) -> None:
    """Last semester's timetables stop being current once the new ones are published."""
    await session.execute(text("""
        WITH old AS (
          UPDATE source_items SET state='discovered',category='archive',content_hash=NULL
          WHERE source_key=:key AND category='timetables' AND state='imported' AND NOT url=ANY(CAST(:urls AS text[]))
          RETURNING document_id)
        UPDATE documents SET status='discarded',updated_at=now() WHERE id IN (SELECT document_id FROM old)
    """), {"key": key, "urls": listed})
    await session.commit()


async def _sync(key: str) -> dict:
    connector_type = CONNECTORS[key]
    async with engine.connect() as lock:
        if not await lock.scalar(text("SELECT pg_try_advisory_lock(hashtext(:key))"), {"key": f"source:{key}"}):
            return {"status": "already_running"}
        await lock.commit()
        counts: dict[str, int] = {}
        try:
            async with SessionLocal() as session:
                await session.execute(text("UPDATE sources SET status='running',last_started_at=now(),last_error=NULL WHERE key=:key"), {"key": key})
                await session.commit()
                async with open_client(key) as client:
                    found = await connector_type(client).discover()
                    await _record_items(session, key, found)
                    # Only items still listed are refreshed, so old addresses are left alone.
                    pending = (await session.execute(text("""
                        SELECT id FROM source_items WHERE source_key=:key AND url=ANY(CAST(:urls AS text[]))
                          AND (category=ANY(CAST(:automatic AS text[])) OR state='imported')
                        ORDER BY published_on DESC NULLS LAST
                    """), {"key": key, "urls": [item.url for item in found], "automatic": list(connector_type.automatic)})).scalars().all()
                    await session.commit()
                    if any(item.category == "timetables" for item in found):
                        await _retire_timetables(session, key, [item.url for item in found])
                    for item_id in pending:
                        outcome = await import_item(client, item_id)
                        counts[outcome] = counts.get(outcome, 0) + 1
                await session.execute(text("UPDATE sources SET status='idle',last_succeeded_at=now() WHERE key=:key"), {"key": key})
                await session.commit()
            return {"status": "completed", "found": len(found), **counts}
        except Exception as exc:
            logger.exception("Sync failed for source %s", key)
            message = str(exc) if isinstance(exc, SourceUnavailable) else "The sync stopped because of an internal error"
            async with SessionLocal() as session:
                await session.execute(text("UPDATE sources SET status='failed',last_error=:error WHERE key=:key"), {"key": key, "error": message})
                await session.commit()
            return {"status": "failed", "error": message}
        finally:
            await lock.execute(text("SELECT pg_advisory_unlock(hashtext(:key))"), {"key": f"source:{key}"})
            await lock.commit()


async def _import(item_id: UUID, user_id: UUID | None) -> str:
    async with SessionLocal() as session:
        key = await session.scalar(text("SELECT source_key FROM source_items WHERE id=:id"), {"id": item_id})
    async with open_client(key) as client:
        return await import_item(client, item_id, user_id=user_id)


async def _import_category(key: str, category: str, user_id: UUID) -> dict:
    async with SessionLocal() as session:
        items = (await session.execute(text("""
            SELECT id FROM source_items WHERE source_key=:key AND category=:category AND state<>'imported'
              AND (doc_type<>'curriculum' OR (department_code IS NOT NULL AND regulation_year IS NOT NULL))
            ORDER BY regulation_year DESC NULLS LAST,published_on DESC NULLS LAST,title
        """), {"key": key, "category": category})).scalars().all()
    counts: dict[str, int] = {}
    async with open_client(key) as client:
        for item_id in items:
            outcome = await import_item(client, item_id, user_id=user_id)
            counts[outcome] = counts.get(outcome, 0) + 1
    return counts


async def _then_dispose(work):
    try:
        return await work
    finally:
        await engine.dispose()


def sync_source(key: str) -> dict:
    """RQ entry point."""
    return asyncio.run(_then_dispose(_sync(key)))


def import_source_item(item_id: str, user_id: str | None = None) -> str:
    """RQ entry point for one item an administrator chose."""
    return asyncio.run(_then_dispose(_import(UUID(item_id), UUID(user_id) if user_id else None)))


def import_source_category(key: str, category: str, user_id: str) -> dict:
    """RQ entry point for a whole category an administrator chose."""
    return asyncio.run(_then_dispose(_import_category(key, category, UUID(user_id))))


def enqueue(function: str, *arguments: str | None) -> None:
    connection = Redis.from_url(get_settings().redis_url, socket_connect_timeout=3, socket_timeout=5)
    try:
        Queue(QUEUE_NAME, connection=connection).enqueue(f"app.workers.sources.{function}", *arguments,
                                                         job_timeout=SYNC_TIMEOUT_SECONDS)
    finally:
        connection.close()


async def enqueue_due_syncs() -> int:
    """Queue enabled sources whose interval has passed. Lost runs are queued again."""
    async with engine.begin() as db:
        due = (await db.execute(text("""
            UPDATE sources SET status='queued',last_started_at=now() WHERE key=ANY(CAST(:keys AS text[])) AND (
              (enabled AND status NOT IN ('queued','running')
                AND (last_started_at IS NULL OR last_started_at<=now()-make_interval(hours=>interval_hours)))
              OR (status IN ('queued','running') AND last_started_at<=now()-CAST(:stale AS interval)))
            RETURNING key
        """), {"keys": list(CONNECTORS), "stale": STALE_AFTER})).scalars().all()
        for key in due:
            await asyncio.to_thread(enqueue, "sync_source", key)
    return len(due)
