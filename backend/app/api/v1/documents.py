import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from app.core.config import get_settings
from app.core.database import get_session
from app.core.auth import require_roles
from app.models.document import Document, DocumentVersion
from app.schemas.documents import DocumentAccepted, DocumentStatus, DocumentType
from app.services.document_storage import DocumentStorage

router = APIRouter(prefix="/admin/documents", tags=["documents"])
logger = logging.getLogger("campus_os.document_storage_cleanup")

admin_user = require_roles("department_admin", "platform_admin")


async def _stage_upload(file: UploadFile, storage: Path | None, max_bytes: int, suffix: str) -> tuple[Path, str, int]:
    if storage is not None:
        storage.mkdir(parents=True, exist_ok=True)
    descriptor, staged_name = tempfile.mkstemp(prefix=".upload-", suffix=suffix,
                                               dir=storage if storage is not None else None)
    staged_path = Path(staged_name)
    digest = hashlib.sha256()
    size = 0
    header = bytearray()
    try:
        with os.fdopen(descriptor, "wb") as staged_file:
            while block := await file.read(1024 * 1024):
                size += len(block)
                if size > max_bytes:
                    raise HTTPException(413, detail={"code": "FILE_TOO_LARGE", "message": "Upload exceeds configured size limit"})
                if len(header) < 1024:
                    header.extend(block[:1024 - len(header)])
                digest.update(block)
                staged_file.write(block)
        if size == 0:
            raise HTTPException(400, detail={"code": "EMPTY_FILE", "message": "Uploaded file is empty"})
        if suffix == ".pdf" and b"%PDF-" not in header:
            raise HTTPException(415, detail={"code": "INVALID_FILE_CONTENT", "message": "The uploaded file does not have a PDF header"})
        return staged_path, digest.hexdigest(), size
    except Exception:
        staged_path.unlink(missing_ok=True)
        raise


async def _cleanup_new_file(session: AsyncSession, storage: DocumentStorage, sha256: str, lock_key: int,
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


@router.post("", response_model=DocumentAccepted, status_code=status.HTTP_202_ACCEPTED,
             dependencies=[Depends(admin_user)])
@router.post("/upload", response_model=DocumentAccepted, status_code=status.HTTP_202_ACCEPTED,
             dependencies=[Depends(admin_user)])
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    doc_type: DocumentType = Form(...),
    metadata: str = Form(default="{}"),
    session: AsyncSession = Depends(get_session),
    user: dict = Depends(admin_user),
) -> DocumentAccepted:
    settings = get_settings()
    if len(metadata) > 65_536:
        raise HTTPException(413, detail={"code": "METADATA_TOO_LARGE", "message": "Metadata exceeds the 64 KiB limit"})
    try:
        metadata_value = json.loads(metadata)
        if not isinstance(metadata_value, dict):
            raise ValueError("metadata must be a JSON object")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(400, detail={"code": "INVALID_METADATA", "message": str(exc)}) from exc
    permitted_roles = metadata_value.get("permitted_roles", ["student", "faculty", "department_admin", "platform_admin"])
    permitted_departments = metadata_value.get("permitted_departments")
    allowed_roles = {"student", "faculty", "department_admin", "platform_admin"}
    if not isinstance(permitted_roles, list) or not permitted_roles or not all(isinstance(role, str) and role in allowed_roles for role in permitted_roles):
        raise HTTPException(400, detail={"code":"INVALID_PERMISSIONS","message":"permitted_roles must be a list of recognized roles"})
    if permitted_departments is not None and (not isinstance(permitted_departments, list) or len(permitted_departments) > 100 or not all(isinstance(x,str) and 0 < len(x.strip()) <= 20 for x in permitted_departments)):
        raise HTTPException(400, detail={"code":"INVALID_PERMISSIONS","message":"permitted_departments must be null or a list of department codes"})
    if user["role"] == "department_admin":
        department = user.get("department_code")
        if not department or (permitted_departments is not None and permitted_departments != [department]):
            raise HTTPException(403, detail={"code":"FORBIDDEN","message":"Department administrators may only upload for their own department"})
        permitted_departments = [department]

    safe_name = Path((file.filename or "upload.bin").replace("\\", "/")).name
    safe_name = "".join(char for char in safe_name if char.isprintable()).strip()[:500]
    suffix = Path(safe_name).suffix.lower()
    supported_types = {".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/markdown"}
    if not safe_name or suffix not in supported_types:
        raise HTTPException(415, detail={"code": "UNSUPPORTED_FILE_TYPE", "message": "Only PDF, TXT, and Markdown files are supported"})

    storage = DocumentStorage(settings)
    staged_path, sha256, file_size = await _stage_upload(file, storage.staging_directory,
                                                         settings.max_upload_bytes, suffix)
    lock_key = int.from_bytes(bytes.fromhex(sha256)[:8], "big", signed=True)
    try:
        await session.execute(text("SELECT pg_advisory_xact_lock(CAST(:key AS bigint))"), {"key": lock_key})
        existing = await session.scalar(select(Document).where(Document.sha256_hash == sha256))
        if existing:
            raise HTTPException(status_code=409, detail={"code": "DUPLICATE_DOCUMENT", "message": "File content already exists", "document_id": str(existing.id)})
    except Exception:
        staged_path.unlink(missing_ok=True)
        raise

    document_id, version_id = uuid4(), uuid4()
    content_type = supported_types[suffix]
    created_permanent_file = False
    try:
        created_permanent_file = await storage.store_staged_file(staged_path, sha256, content_type)
    except Exception:
        await session.rollback()
        # The remote upload might have succeeded even if the HTTP response was lost.
        await _cleanup_new_file(session, storage, sha256, lock_key, True)
        raise
    finally:
        staged_path.unlink(missing_ok=True)
    document = Document(id=document_id, filename=safe_name, sha256_hash=sha256, doc_type=doc_type,
                        status="pending", content_type=content_type, file_size_bytes=file_size,
                        storage_key=sha256, uploaded_by=user["id"], metadata_json=metadata_value,
                        permitted_roles=permitted_roles, permitted_departments=permitted_departments)
    version = DocumentVersion(id=version_id, document_id=document_id, version_number=1,
                              sha256_hash=sha256, metadata_json=metadata_value)
    processing_job_id = uuid4()
    try:
        session.add_all([document, version])
        await session.execute(text("INSERT INTO processing_jobs(id,document_id,version_id,stage,status) VALUES(:id,:document,:version,'queued','pending')"),
                              {"id":processing_job_id,"document":document_id,"version":version_id})
        await session.execute(text("INSERT INTO ingestion_outbox(processing_job_id) VALUES(:id)"),
                              {"id":processing_job_id})
        await session.execute(text(
            "INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) "
            "VALUES(:id,:user_id,'document.uploaded','document',:entity_id,CAST(:context AS jsonb),:request_id)"),
            {"id": uuid4(), "user_id": user["id"], "entity_id": document_id,
             "context": json.dumps({"filename": safe_name, "sha256": sha256}),
             "request_id": getattr(request.state, "request_id", None)})
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        duplicate = await session.scalar(select(Document).where(Document.sha256_hash == sha256))
        if duplicate:
            raise HTTPException(409, detail={"code": "DUPLICATE_DOCUMENT", "message": "File content already exists",
                                             "document_id": str(duplicate.id)}) from exc
        await _cleanup_new_file(session, storage, sha256, lock_key, created_permanent_file)
        raise
    except Exception:
        await session.rollback()
        await _cleanup_new_file(session, storage, sha256, lock_key, created_permanent_file)
        raise
    request_id = getattr(request.state, "request_id", uuid4())
    return DocumentAccepted(document_id=document_id, version_id=version_id, status="pending",
                            status_url=f"/api/v1/admin/documents/{document_id}", request_id=request_id)


@router.get("/{document_id}", response_model=DocumentStatus, dependencies=[Depends(admin_user)])
async def get_document(document_id: UUID, session: AsyncSession = Depends(get_session), user: dict = Depends(admin_user)):
    row = (await session.execute(text("""
      SELECT d.id,d.filename,d.doc_type,d.status,d.sha256_hash,d.file_size_bytes,d.error_code,d.error_message,d.created_at,
        d.metadata->'unverified_extractions' AS unverified_extractions,
        j.stage AS processing_stage,COALESCE(j.attempts,0) AS attempts,d.permitted_departments
      FROM documents d LEFT JOIN LATERAL
        (SELECT stage,attempts FROM processing_jobs WHERE document_id=d.id ORDER BY created_at DESC LIMIT 1) j ON true
      WHERE d.id=:id
    """), {"id":document_id})).mappings().first()
    if row is None:
        raise HTTPException(404, detail={"code": "DOCUMENT_NOT_FOUND", "message": "Document does not exist"})
    if user["role"]=="department_admin" and (row["permitted_departments"] is None or user.get("department_code") not in row["permitted_departments"]):
        raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Document is outside your department"})
    return dict(row)


@router.get("", dependencies=[Depends(admin_user)])
async def list_documents(request: Request, doc_type: DocumentType | None = None, status_filter: str | None = Query(default=None, alias="status"),
                         page: int = Query(1,ge=1), limit: int = Query(20,ge=1,le=100),
                         user: dict = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    where=[];params={}
    if user["role"]=="department_admin":
        where.append("permitted_departments ? :department");params["department"]=user.get("department_code") or ""
    if doc_type:
        where.append("doc_type=:doc_type");params["doc_type"]=doc_type
    if status_filter:
        if status_filter not in {"pending","processing","text_extracted","indexed","failed","discarded"}:
            raise HTTPException(422,detail={"code":"INVALID_STATUS","message":"Unknown document status"})
        where.append("status=:status");params["status"]=status_filter
    clause=(" WHERE "+" AND ".join(where)) if where else ""
    total=(await session.execute(text("SELECT count(*) FROM documents"+clause),params)).scalar_one()
    params.update({"limit":limit,"offset":(page-1)*limit})
    rows=(await session.execute(text("SELECT id,filename,doc_type,status,sha256_hash,file_size_bytes,error_code,error_message,created_at FROM documents"+clause+" ORDER BY created_at DESC LIMIT :limit OFFSET :offset"),params)).mappings().all()
    return {"items":[dict(row) for row in rows],"total":total,"page":page,"limit":limit,
            "request_id":str(request.state.request_id)}


class ProcessingStatusUpdate(BaseModel):
    status: str
    stage: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@router.post("/{document_id}/retry", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(admin_user)])
async def retry_document(document_id: UUID, request: Request, user: dict = Depends(admin_user),
                         session: AsyncSession = Depends(get_session)):
    row=(await session.execute(text("SELECT d.status,d.permitted_departments,v.id AS version_id FROM documents d JOIN document_versions v ON v.document_id=d.id WHERE d.id=:id ORDER BY v.version_number DESC LIMIT 1"),{"id":document_id})).mappings().first()
    if not row: raise HTTPException(404,detail={"code":"DOCUMENT_NOT_FOUND","message":"Document does not exist"})
    if user["role"]=="department_admin" and (row["permitted_departments"] is None or user.get("department_code") not in row["permitted_departments"]):
        raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Document is outside your department"})
    if row["status"] in {"processing","pending"}: raise HTTPException(409,detail={"code":"DOCUMENT_PROCESSING","message":"Document is already queued or processing"})
    if row["status"]=="indexed": raise HTTPException(409,detail={"code":"DOCUMENT_ALREADY_INDEXED","message":"Indexed documents cannot be retried; upload a new version to reprocess"})
    job_id=uuid4()
    await session.execute(text("UPDATE documents SET status='pending',error_code=NULL,error_message=NULL,updated_at=now() WHERE id=:id"),{"id":document_id})
    await session.execute(text("INSERT INTO processing_jobs(id,document_id,version_id,stage,status) VALUES(:id,:document,:version,'queued','pending')"),{"id":job_id,"document":document_id,"version":row["version_id"]})
    await session.execute(text("INSERT INTO ingestion_outbox(processing_job_id) VALUES(:id)"),{"id":job_id})
    await session.commit()
    return {"document_id":str(document_id),"status":"pending","request_id":str(request.state.request_id)}


@router.patch("/{document_id}/status", dependencies=[Depends(admin_user)])
async def update_document_status(document_id: UUID, body: ProcessingStatusUpdate, request: Request,
                                user: dict = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    if body.status not in {"processing","failed","discarded"}:
        raise HTTPException(422,detail={"code":"INVALID_STATUS","message":"Unknown document status"})
    if body.status == "failed" and not body.error_message:
        raise HTTPException(422,detail={"code":"ERROR_MESSAGE_REQUIRED","message":"A failed status requires an error message"})
    if user["role"]=="department_admin":
        row=(await session.execute(text("SELECT permitted_departments FROM documents WHERE id=:id"),{"id":document_id})).mappings().first()
        if not row: raise HTTPException(404,detail={"code":"DOCUMENT_NOT_FOUND","message":"Document does not exist"})
        if row["permitted_departments"] is None or user.get("department_code") not in row["permitted_departments"]:
            raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Document is outside your department"})
    result=await session.execute(text("UPDATE documents SET status=:status,error_code=:code,error_message=:message,updated_at=now() WHERE id=:id"),
        {"status":body.status,"code":body.error_code,"message":body.error_message,"id":document_id})
    if result.rowcount == 0:
        raise HTTPException(404,detail={"code":"DOCUMENT_NOT_FOUND","message":"Document does not exist"})
    await session.execute(text("""
      UPDATE processing_jobs SET status=:job_status,stage=COALESCE(:stage,stage),
        attempts=attempts+CASE WHEN :job_status='processing' THEN 1 ELSE 0 END,
        started_at=CASE WHEN :job_status='processing' THEN COALESCE(started_at,now()) ELSE started_at END,
        finished_at=CASE WHEN :job_status IN ('completed','failed') THEN now() ELSE finished_at END,
        error_code=:code,error_message=:message
      WHERE id=(SELECT id FROM processing_jobs WHERE document_id=:id ORDER BY created_at DESC LIMIT 1)
    """),{"job_status":{"processing":"processing","failed":"failed","discarded":"failed"}[body.status],
      "stage":body.stage,"code":body.error_code,"message":body.error_message,"id":document_id})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:user,'document.status_changed','document',:entity,CAST(:context AS jsonb),:request)"),
      {"id":uuid4(),"user":user["id"],"entity":document_id,"context":json.dumps({"status":body.status,"stage":body.stage,"error_code":body.error_code}),"request":request.state.request_id})
    await session.commit()
    return {"document_id":str(document_id),"status":body.status,"request_id":str(request.state.request_id)}
