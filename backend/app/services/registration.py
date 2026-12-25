"""Store a new document and queue it for processing, for uploads and source connectors."""
from dataclasses import dataclass
import json
import logging
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document, DocumentVersion
from app.services.document_storage import DocumentStorage

logger = logging.getLogger("campus_os.document_storage_cleanup")


class DuplicateDocument(Exception):
    def __init__(self, document_id: UUID) -> None:
        super().__init__("File content already exists")
        self.document_id = document_id


@dataclass(frozen=True)
class NewDocument:
    staged_path: Path
    sha256: str
    size: int
    filename: str
    content_type: str
    doc_type: str
    metadata: dict
    permitted_roles: list[str]
    permitted_departments: list[str] | None
    uploaded_by: UUID | None = None
    request_id: UUID | None = None


async def cleanup_new_file(session: AsyncSession, storage: DocumentStorage, sha256: str, lock_key: int,
                            created_permanent_file: bool) -> None:
    if not created_permanent_file:
        return
    try:
        # Serialize cleanup with uploads of the same content hash. If a concurrent
        # request committed a document while this request rolled back, keep its file.
        await session.execute(text("SELECT pg_advisory_xact_lock(CAST(:key AS bigint))"), {"key": lock_key})
        referenced = await session.scalar(select(Document.id).where(Document.sha256_hash == sha256))
        if referenced is None:
            await storage.delete_file(sha256)
        await session.commit()
    except Exception:
        await session.rollback()
        logger.exception("Immediate document storage cleanup failed for key %s", sha256)
        try:
            await session.execute(text("""
              INSERT INTO storage_cleanup_outbox(storage_key,last_error)
              VALUES(:key,'Immediate storage cleanup failed')
              ON CONFLICT(storage_key) DO UPDATE SET available_at=now(),last_error=EXCLUDED.last_error
            """), {"key": sha256})
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Could not persist storage cleanup for upload key %s", sha256)


async def register_document(session: AsyncSession, storage: DocumentStorage, new: NewDocument) -> tuple[UUID, UUID]:
    """Commit the document, its first version, and a durable processing job. Consumes the staged file."""
    lock_key = int.from_bytes(bytes.fromhex(new.sha256)[:8], "big", signed=True)
    try:
        await session.execute(text("SELECT pg_advisory_xact_lock(CAST(:key AS bigint))"), {"key": lock_key})
        existing = await session.scalar(select(Document.id).where(Document.sha256_hash == new.sha256))
        if existing:
            raise DuplicateDocument(existing)
    except Exception:
        new.staged_path.unlink(missing_ok=True)
        raise

    document_id, version_id, processing_job_id = uuid4(), uuid4(), uuid4()
    created_permanent_file = False
    try:
        created_permanent_file = await storage.store_staged_file(new.staged_path, new.sha256, new.content_type)
    except Exception:
        await session.rollback()
        # The remote upload might have succeeded even if the HTTP response was lost.
        await cleanup_new_file(session, storage, new.sha256, lock_key, True)
        raise
    finally:
        new.staged_path.unlink(missing_ok=True)
    document = Document(id=document_id, filename=new.filename, sha256_hash=new.sha256, doc_type=new.doc_type,
                        status="pending", content_type=new.content_type, file_size_bytes=new.size,
                        storage_key=new.sha256, uploaded_by=new.uploaded_by, metadata_json=new.metadata,
                        permitted_roles=new.permitted_roles, permitted_departments=new.permitted_departments)
    version = DocumentVersion(id=version_id, document_id=document_id, version_number=1,
                              sha256_hash=new.sha256, metadata_json=new.metadata)
    try:
        session.add_all([document, version])
        await session.execute(text("INSERT INTO processing_jobs(id,document_id,version_id,stage,status) VALUES(:id,:document,:version,'queued','pending')"),
                              {"id": processing_job_id, "document": document_id, "version": version_id})
        await session.execute(text("INSERT INTO ingestion_outbox(processing_job_id) VALUES(:id)"), {"id": processing_job_id})
        await session.execute(text(
            "INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) "
            "VALUES(:id,:user_id,:action,'document',:entity_id,CAST(:context AS jsonb),:request_id)"),
            {"id": uuid4(), "user_id": new.uploaded_by, "entity_id": document_id,
             "action": "document.imported" if new.metadata.get("source") else "document.uploaded",
             "context": json.dumps({"filename": new.filename, "sha256": new.sha256, "source": new.metadata.get("source")}),
             "request_id": new.request_id})
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        duplicate = await session.scalar(select(Document.id).where(Document.sha256_hash == new.sha256))
        if duplicate:
            raise DuplicateDocument(duplicate) from exc
        await cleanup_new_file(session, storage, new.sha256, lock_key, created_permanent_file)
        raise
    except Exception:
        await session.rollback()
        await cleanup_new_file(session, storage, new.sha256, lock_key, created_permanent_file)
        raise
    return document_id, version_id
