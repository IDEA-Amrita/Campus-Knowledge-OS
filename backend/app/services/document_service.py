"""Adding documents: checks, duplicate detection, storage, and the background job that reads them."""

import asyncio
import hashlib
from concurrent.futures import Executor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import structlog
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from fastapi import Request
from sqlalchemy import and_, delete, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import get_embeddings
from app.ai.notice_reader import read_with_model
from app.core.config import get_settings
from app.core.database import get_sessionmaker
from app.core.storage import get_storage
from app.models import (
    CampusChunk,
    CurriculumChunk,
    CurriculumCourse,
    CurriculumPrerequisite,
    Document,
    ExamEntry,
    Notice,
    NoticeChunk,
    PyqPaper,
    TimetableEntry,
)
from app.processing.common.pdf_reader import WORD, ExtractionError
from app.processing.notices.metadata_extractor import read_notice, title_from_filename
from app.processing.pipeline import Parsed, parse_file
from app.services import audit, notice_service, pyq_service
from app.services.timetable_service import shown

log = structlog.get_logger()
MIME_TYPES = {".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/markdown"}
PICTURES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}  # For notices and papers.
PAPERS_ONLY = {".docx": WORD}  # Lab questions are often written in Word.
WITH_PICTURES = ("notice", "pyq")
INBOXES = (("notices", "notice"), ("pyq", "pyq"))
SUMMARY_TRIES = 4
DOUBTED = (
    "This new version holds far less than the one in use, which stays for now. "
    "Open the original, and choose Try again if it is right"
)
KEPT_TEXT = 40_000  # Characters of a notice kept to compare its versions.
_pool: ArqRedis | None = None


async def get_pool() -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None


async def enqueue(document_id: UUID) -> None:
    """The job id stops the same document from being queued twice."""
    pool = await get_pool()
    await pool.enqueue_job("ingest_document", str(document_id), _job_id=f"ingest:{document_id}")


def problem_with(content: bytes, suffix: str, doc_type: str = "") -> str | None:
    if not content:
        return "The file is empty"
    if doc_type in WITH_PICTURES and suffix in PICTURES:
        real = content.startswith(b"\xff\xd8\xff" if suffix != ".png" else b"\x89PNG\r\n\x1a\n")
        return None if real else "The file is not a picture"
    if doc_type == "pyq" and suffix in PAPERS_ONLY:
        return None if content.startswith(b"PK\x03\x04") else "The file is not a Word document"
    if doc_type == "pyq" and suffix not in MIME_TYPES:
        return "Only PDF, Word (.docx), JPG, PNG, text and Markdown files can be added"
    if doc_type in WITH_PICTURES and suffix not in MIME_TYPES:
        return "Only PDF, JPG, PNG, text and Markdown files can be added"
    if suffix not in MIME_TYPES:
        return "Only PDF, text and Markdown files can be added"
    if suffix == ".pdf" and b"%PDF-" not in content[:1024]:
        return "The file is not a PDF"
    return None


async def add_document(
    db: AsyncSession,
    *,
    content: bytes,
    filename: str,
    doc_type: str,
    title: str | None = None,
    source_url: str | None = None,
    metadata: dict[str, Any] | None = None,
    permitted_roles: list[str] | None = None,
    permitted_departments: list[str] | None = None,
    origin: str = "admin_upload",
    uploaded_by: UUID | None = None,
    request: Request | None = None,
) -> tuple[UUID, bool]:
    """Returns the document and whether it is new. A file with the same bytes is never stored twice."""
    digest = hashlib.sha256(content).hexdigest()
    document_id, suffix = uuid4(), Path(filename).suffix.lower()
    key = f"{doc_type}/{document_id}/original{suffix}"
    values: dict[str, Any] = {
        "id": document_id,
        "filename": Path(filename).name[-500:],
        "title": title,
        "source_url": source_url,
        "storage_path": key,
        "mime_type": (MIME_TYPES | PICTURES | PAPERS_ONLY)[suffix],
        "sha256_hash": digest,
        "doc_type": doc_type,
        "source_origin": origin,
        "file_size_bytes": len(content),
        "uploaded_by": uploaded_by,
        "permitted_departments": permitted_departments,
        "metadata_json": metadata or {},
    }
    if permitted_roles is not None:
        values["permitted_roles"] = permitted_roles
    created = await db.scalar(
        pg_insert(Document).values(values).on_conflict_do_nothing(index_elements=["sha256_hash"]).returning(Document.id)
    )
    if created is None:
        existing = (await db.execute(select(Document.id).where(Document.sha256_hash == digest))).scalar_one()
        audit.record(db, request, "document.duplicate_discarded", uploaded_by, "document", existing)
        await db.commit()
        return existing, False
    # The row is committed after the file, so a row never points to a missing file.
    await get_storage().save(key, content)
    audit.record(db, request, "document.uploaded", uploaded_by, "document", document_id, doc_type=doc_type)
    await db.commit()
    return document_id, True


def _inbox_files(folder: Path) -> list[tuple[Path, tuple[int, int]]]:
    if not folder.is_dir():
        return []
    files = [path for path in sorted(folder.iterdir()) if path.is_file() and not path.name.startswith((".", "~"))]
    return [(path, (path.stat().st_size, path.stat().st_mtime_ns)) for path in files]


def _set_aside(path: Path, outcome: str) -> None:
    """Moves a file that was dealt with. Nothing dropped into the inbox is ever deleted."""
    folder = path.parent / outcome
    folder.mkdir(exist_ok=True)
    target = folder / path.name
    if target.exists():
        target = folder / f"{path.stem}-{datetime.now(UTC):%Y%m%d%H%M%S%f}{path.suffix}"
    path.rename(target)


async def scan_inbox(ctx: dict[str, Any]) -> None:
    """Adds files dropped into data/inbox/notices and data/inbox/pyq. A file counts once it stopped growing between
    two looks."""
    seen: dict[Path, tuple[int, int]] = ctx.setdefault("inbox", {})
    files: list[tuple[Path, tuple[int, int]]] = []
    kinds: dict[Path, str] = {}
    for folder, kind in INBOXES:
        waiting = await asyncio.to_thread(_inbox_files, get_settings().inbox_root / folder)
        files += waiting
        kinds |= {path: kind for path, _ in waiting}
    for path, state in files:
        if seen.get(path) != state:
            continue
        limit = get_settings().max_upload_mb * 1024 * 1024
        content = await asyncio.to_thread(path.read_bytes) if state[0] <= limit else b""
        problem = (
            problem_with(content, path.suffix.lower(), kinds[path]) if content else "The file is empty or too large"
        )
        async with get_sessionmaker()() as db:
            if problem:
                audit.record(db, None, "document.refused", None, "document", None, filename=path.name, reason=problem)
                await db.commit()
            else:
                document_id, created = await add_document(
                    db, content=content, filename=path.name, doc_type=kinds[path], origin="watched_folder"
                )
                if created:
                    await enqueue(document_id)
        await asyncio.to_thread(_set_aside, path, "refused" if problem else "processed")
    ctx["inbox"] = dict(files)


async def requeue_waiting(ctx: dict[str, Any]) -> None:
    """Picks up documents whose job was lost, for example when Redis or the worker stopped."""
    async with get_sessionmaker()() as db:
        old = datetime.now(UTC) - timedelta(minutes=2)
        rows = await db.scalars(
            select(Document.id)
            .where(Document.status.in_(("pending", "processing")), Document.created_at < old)
            .order_by(Document.created_at)
            .limit(500)
        )
        for document_id in rows:
            await enqueue(document_id)


async def summarise_waiting(_: dict[str, Any]) -> None:
    """Writes a missing short version later, because the free language models are often busy. One notice at a time."""
    async with get_sessionmaker()() as db:
        tries = func.coalesce(Document.metadata_json["extraction"]["summary_tries"].as_integer(), 0)
        # Until an administrator confirmed it with a short version of their own.
        waiting = or_(
            Notice.status == "pending_verification",
            and_(Notice.status == "active", Notice.admin_verified.is_(False)),
        )
        document = await db.scalar(
            select(Document)
            .join(Notice, Notice.document_id == Document.id)
            .where(
                Document.status == "indexed",
                waiting,
                Notice.plain_summary.is_(None),
                tries < SUMMARY_TRIES,
            )
            .order_by(tries, Document.created_at.desc())
            .limit(1)
        )
        if document is None:
            return
        report = dict(document.metadata_json["extraction"])
        pages = [notice_service.text_of(document)]
        facts, read_by = await read_with_model(read_notice(pages, pages), pages)
        if read_by == "rules":
            return  # Nobody was free. That does not count as a try.
        # The dates stay as they are, because an administrator may be checking them right now.
        await db.execute(
            update(Notice)
            .where(Notice.document_id == document.id, waiting)
            .values(plain_summary=facts["plain_summary"])
        )
        report["summary_tries"] = report.get("summary_tries", 0) + 1
        if report["read_by"] == "rules" and facts["plain_summary"]:
            report["read_by"] = "rules_and_model"
        document.metadata_json = {**document.metadata_json, "extraction": report}
        await db.commit()


async def ingest(document_id: UUID, executor: Executor | None = None) -> str:
    """Read, embed and store one document. Running it again replaces the earlier result."""
    async with get_sessionmaker()() as db:
        document = await db.get(Document, document_id)
        if document is None or document.status in ("indexed", "discarded"):
            return "nothing to do"
        await db.execute(update(Document).where(Document.id == document_id).values(status="processing"))
        await db.commit()
        settings, metadata = get_settings(), dict(document.metadata_json)
        title = document.title or Path(document.filename).stem
        try:
            if document.doc_type == "curriculum" and not (
                metadata.get("department_code") and metadata.get("regulation_year")
            ):
                raise ExtractionError("A curriculum needs its department and regulation year")
            path = get_storage().path(document.storage_path)
            parsed = await asyncio.get_running_loop().run_in_executor(
                executor,
                parse_file,
                path,
                document.mime_type,
                document.doc_type,
                title,
                metadata,
                settings.ocr_max_pages,
            )
            if not parsed.chunks:
                raise ExtractionError("No readable text was found")
            if parsed.notice is not None:
                parsed.notice, parsed.report["read_by"] = await read_with_model(parsed.notice, parsed.pages)
                parsed.report["text"] = "\n".join(parsed.pages)[:KEPT_TEXT]
                name = document.title or parsed.notice["title"] or title_from_filename(document.filename)
                issued = parsed.notice["issue_date"]
                heading = f"{name} (notice issued {issued.day} {issued:%B %Y})" if issued else f"{name} (notice)"
                for chunk in parsed.chunks:
                    chunk["content"] = f"{heading}\n{chunk['content']}"
            vectors = await get_embeddings().embed_documents([chunk["content"] for chunk in parsed.chunks])
            # Two runs of one document would both clear the old rows and then both add theirs.
            await db.execute(select(Document.id).where(Document.id == document_id).with_for_update())
            if older := metadata.get("replaces"):
                await _replace(db, document, parsed, UUID(older))
            await _store(db, document, parsed, vectors)
            status, error = "indexed", None
            metadata.pop("replaces", None)
            metadata.pop("doubted", None)
        except Exception as problem:
            await db.rollback()
            expected = isinstance(problem, ExtractionError)
            status = "failed"
            error = str(problem) if expected else f"Reading failed ({type(problem).__name__}). See the worker log"
            if not expected:
                log.exception("ingest_failed", document_id=str(document_id))
        values: dict[str, Any] = {"status": status, "error_message": error}
        if error == DOUBTED:
            values["metadata_json"] = {**metadata, "doubted": True}  # "Try again" accepts it.
        if status == "indexed":
            values |= {
                "page_count": parsed.page_count,
                "ingested_at": datetime.now(UTC),
                "metadata_json": {**metadata, "extraction": parsed.report},
            }
        await db.execute(update(Document).where(Document.id == document_id).values(values))
        audit.record(db, None, f"document.{status}", None, "document", document_id)
        await db.commit()
        return status


async def _replace(db: AsyncSession, document: Document, parsed: Parsed, older: UUID) -> None:
    """Hides the version that this one replaces, in the same step that stores the new one."""
    old = await db.get(Document, older)
    if old is None or old.status == "discarded":
        return
    if not document.metadata_json.get("doubted"):
        # A wrong file at the usual address must not empty a timetable or a curriculum.
        for model, rows in ((CurriculumCourse, parsed.courses), (TimetableEntry, parsed.classes)):
            before = await db.scalar(select(func.count()).select_from(model).where(model.document_id == older)) or 0
            if 2 * len(rows or []) < before:
                raise ExtractionError(DOUBTED)
    # A course is stored once for each programme and regulation, so the old rows make room.
    for table in (CurriculumChunk, CurriculumCourse):
        await db.execute(delete(table).where(table.document_id == older))
    await db.execute(update(Document).where(Document.id == older).values(status="discarded"))
    audit.record(db, None, "document.replaced", None, "document", document.id, older=str(older))


async def _store(db: AsyncSession, document: Document, parsed: Parsed, vectors: list[list[float]]) -> None:
    tables = (CurriculumChunk, CurriculumCourse, CampusChunk, TimetableEntry, ExamEntry, NoticeChunk, PyqPaper)
    for model in tables:
        await db.execute(delete(model).where(model.document_id == document.id))
    if parsed.paper is not None:
        kept = await pyq_service.store(db, document, parsed.paper, parsed.questions, vectors)
        if not document.title:
            await db.execute(update(Document).where(Document.id == document.id).values(title=kept["title"]))
        parsed.report["units_from"] = kept["units_from"]
        return
    owner = {"document_id": document.id}
    rows = [{**chunk, **owner, "embedding": vector} for chunk, vector in zip(parsed.chunks, vectors, strict=True)]
    if parsed.notice is not None:
        notice = await notice_service.store(db, document, parsed.notice, parsed.pages)
        await db.execute(insert(NoticeChunk), [{**row, "notice_id": notice.id} for row in rows])
        return
    if document.doc_type == "campus":
        await db.execute(insert(CampusChunk), rows)
        if parsed.classes:
            await db.execute(insert(TimetableEntry), [{**one, **owner} for one in await _named(db, parsed.classes)])
        if parsed.exams:
            await db.execute(insert(ExamEntry), [{**entry, **owner} for entry in parsed.exams])
        return
    course_ids = await _store_courses(db, document, parsed.courses)
    values = []
    for row in rows:
        details = row.pop("metadata")
        values.append({**row, "metadata_json": details, "course_id": course_ids.get(details.get("course_code"))})
    await db.execute(insert(CurriculumChunk), values)


async def _named(db: AsyncSession, classes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The classes of a timetable, with a name from the curricula where it prints only a code."""
    codes = {
        one["course_code"] for one in classes if one["course_code"] and one["title"].startswith(one["course_code"])
    }
    if not codes:
        return classes
    course = CurriculumCourse
    rows = select(course.course_code, course.course_name).where(course.course_code.in_(codes))
    names = {code: name for code, name in await db.execute(rows.order_by(course.regulation_year))}
    return [
        {**one, "title": shown(one["title"], one["course_code"], names.get(one["course_code"]))[:255]}
        if one["course_code"] in names else one
        for one in classes
    ]  # fmt: skip


async def _store_courses(db: AsyncSession, document: Document, courses: list[dict[str, Any]]) -> dict[str, UUID]:
    if not courses:
        return {}
    shared = {
        "document_id": document.id,
        "department_code": document.metadata_json["department_code"],
        "regulation_year": document.metadata_json["regulation_year"],
    }
    rows = [{**{key: value for key, value in course.items() if key != "prerequisites"}, **shared} for course in courses]
    # Another document may already hold a course of the same programme and regulation. The first one stays.
    stored = await db.execute(
        pg_insert(CurriculumCourse)
        .on_conflict_do_nothing()
        .returning(CurriculumCourse.course_code, CurriculumCourse.id),
        rows,
    )
    ids: dict[str, UUID] = {code: course_id for code, course_id in stored}
    links = [
        {"course_id": ids[course["course_code"]], "prerequisite_code": code, "prerequisite_id": ids.get(code)}
        for course in courses
        if course["course_code"] in ids
        for code in course["prerequisites"]
    ]
    if links:
        await db.execute(insert(CurriculumPrerequisite), links)
    return ids
