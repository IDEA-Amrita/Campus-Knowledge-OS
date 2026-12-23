"""RQ ingestion job for text extraction, chunking, and basic domain records."""
import asyncio
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pymupdf
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.services.ai import embed_texts
from app.services.document_storage import DocumentStorage
from app.workers.retry_policy import MAX_PROCESSING_ATTEMPTS, is_retryable_error, retry_delay


def _extract_pages(path: Path, content_type: str) -> list[str]:
    if content_type == "text/plain" or path.suffix.lower() in {".txt", ".md"}:
        return [path.read_text(encoding="utf-8", errors="replace")]
    with pymupdf.open(path) as pdf:
        return [page.get_text("text") for page in pdf]


def _structural_chunks(pages: list[str]) -> list[dict]:
    chunks: list[dict] = []
    for page_number, page in enumerate(pages, 1):
        section = ""
        current: list[str] = []
        char_count = 0

        def flush() -> None:
            nonlocal current, char_count
            content = "\n".join(current).strip()
            if content:
                kind = "syllabus_unit" if re.search(r"\b(unit|chapter|module)\s+[ivx\d]+", section, re.I) else "general"
                chunks.append({"content": content, "page_number": page_number,
                               "section": section or None, "chunk_type": kind})
            current, char_count = [], 0

        for raw_line in page.splitlines():
            line = raw_line.strip()
            if not line:
                if current and char_count < 5500:
                    current.append("")
                continue
            heading = len(line) <= 120 and (
                line.isupper() or re.match(r"^(unit|chapter|semester|module|course\s+outcomes?)\b", line, re.I)
            )
            if heading:
                flush()
                section, current, char_count = line, [line], len(line)
                continue
            if char_count + len(line) > 6000:
                flush()
            while len(line) > 6000:
                split_at = line.rfind(" ", 0, 6000)
                if split_at < 1000:
                    split_at = 6000
                current.append(line[:split_at])
                char_count += split_at
                flush()
                line = line[split_at:].lstrip()
            current.append(line)
            char_count += len(line)
        flush()
    return [{**chunk, "ordinal": ordinal} for ordinal, chunk in enumerate(chunks)]


def _date_matches(value: str) -> list[date]:
    found = []
    pattern = r"\b(\d{4})-(\d{2})-(\d{2})\b|\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b"
    for match in re.finditer(pattern, value):
        try:
            if match.group(1):
                found.append(date(int(match.group(1)), int(match.group(2)), int(match.group(3))))
            else:
                found.append(date(int(match.group(6)), int(match.group(5)), int(match.group(4))))
        except ValueError:
            continue
    return found


def _notice_candidates(pages: list[str]) -> dict:
    text = "\n".join(pages)
    actions = [line.strip()[:2000] for line in text.splitlines()
               if line.strip() and re.search(r"\b(submit|register|apply|pay|attend|bring|upload|complete|report)\b", line, re.I)]
    return {"dates": [item.isoformat() for item in _date_matches(text)],
            "action_candidates": actions, "verified": False}


def _has_complete_embeddings(vectors: list[list[float]] | None, expected_count: int) -> bool:
    return vectors is not None and expected_count > 0 and len(vectors) == expected_count


async def _embed_in_batches(contents: list[str], batch_size: int = 100) -> list[list[float]] | None:
    """Embed every item in bounded batches, returning None on incomplete output."""
    if not contents:
        return []
    vectors: list[list[float]] = []
    for start in range(0, len(contents), batch_size):
        batch = await embed_texts(contents[start:start + batch_size])
        if batch is None or len(batch) != min(batch_size, len(contents) - start):
            return None
        vectors.extend(batch)
    return vectors


async def _schedule_ingestion_retry(session, document_id: UUID, processing_job_id: UUID,
                                    message: str, attempt: int) -> int:
    """Return a transiently failed job to the durable outbox with backoff."""
    delay = retry_delay(attempt)
    await session.execute(text("""
        UPDATE documents SET status='pending',error_code='RETRY_SCHEDULED',
          error_message=:error,updated_at=now() WHERE id=:id
    """), {"error": message, "id": document_id})
    await session.execute(text("""
        UPDATE processing_jobs SET status='pending',stage='retry_scheduled',
          error_code='RETRY_SCHEDULED',error_message=:error,finished_at=NULL
        WHERE id=:job
    """), {"error": message, "job": processing_job_id})
    await session.execute(text("""
        UPDATE ingestion_outbox SET available_at=now()+make_interval(secs=>:delay),
          dispatched_at=NULL,last_error=:error WHERE processing_job_id=:job
    """), {"delay": delay, "error": message, "job": processing_job_id})
    await session.commit()
    return delay


def _questions(pages: list[str]) -> list[dict]:
    questions: list[dict] = []
    pattern = re.compile(r"(?m)^\s*(?:Q(?:uestion)?\s*)?(\d{1,2})[.) :]\s*(.*)$", re.I)
    for page_number, page in enumerate(pages, 1):
        matches = list(pattern.finditer(page))
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(page)
            body = (match.group(2) + page[match.end():end]).strip()
            body = re.sub(r"\n\s*OR\s*\n", " [OR] ", body, flags=re.I)
            marks_match = re.search(r"(?:\[(\d+)\s*M\]|\((\d+)\s*marks?\))\s*$", body, re.I)
            marks = int(next(value for value in marks_match.groups() if value)) if marks_match else None
            if marks_match:
                body = body[:marks_match.start()].strip()
            if body:
                questions.append({"question_number": match.group(1), "question_text": body,
                                  "marks": marks, "page_number": page_number,
                                  "is_or_alternative": "[OR]" in body, "topic_tag": None, "unit_number": None})
    return questions


async def _process(document_id: UUID, processing_job_id: UUID | None = None) -> dict:
    settings = get_settings()
    if processing_job_id is None:
        # Compatibility for jobs queued by older versions, which passed only a document ID.
        async with SessionLocal() as lookup_session:
            processing_job_id = await lookup_session.scalar(text("""
                SELECT id FROM processing_jobs WHERE document_id=:document AND status='pending'
                ORDER BY created_at DESC LIMIT 1
            """), {"document": document_id})
        if processing_job_id is None:
            return {"status": "no_pending_job"}
    lock_key = int.from_bytes(hashlib.blake2b(processing_job_id.bytes, digest_size=8).digest(), "big", signed=True)
    async with engine.connect() as lock_connection:
        acquired = await lock_connection.scalar(text("SELECT pg_try_advisory_lock(CAST(:key AS bigint))"), {"key": lock_key})
        await lock_connection.commit()
        if not acquired:
            return {"status": "already_running", "processing_job_id": str(processing_job_id)}
        try:
            async with SessionLocal() as session:
                job = (await session.execute(text("""
                    SELECT id,status FROM processing_jobs
                    WHERE id=:job AND document_id=:document FOR UPDATE
                """), {"job": processing_job_id, "document": document_id})).mappings().first()
                if job is None:
                    return {"status": "missing_job", "processing_job_id": str(processing_job_id)}
                if job["status"] not in {"pending", "processing"}:
                    return {"status": job["status"], "processing_job_id": str(processing_job_id)}
                row = (await session.execute(text("""
                    SELECT d.*,v.id AS version_id FROM processing_jobs j
                    JOIN documents d ON d.id=j.document_id
                    JOIN document_versions v ON v.id=j.version_id
                    WHERE j.id=:job AND j.document_id=:document
                """), {"job": processing_job_id, "document": document_id})).mappings().first()
                if row is None:
                    return {"status": "missing_document_or_version", "processing_job_id": str(processing_job_id)}
                await session.execute(text("UPDATE documents SET status='processing',error_code=NULL,error_message=NULL,updated_at=now() WHERE id=:id"), {"id": document_id})
                await session.execute(text("""
                    UPDATE processing_jobs SET status='processing',stage='extracting',attempts=attempts+1,started_at=now(),
                        finished_at=NULL,error_code=NULL,error_message=NULL
                    WHERE id=:job
                """), {"job": processing_job_id})
                await session.commit()
                try:
                    storage = DocumentStorage(settings)
                    file_path, temporary_file = await storage.download_to_temp(row["storage_key"], row["filename"])
                    try:
                        pages = _extract_pages(file_path, row["content_type"])
                    finally:
                        if temporary_file:
                            file_path.unlink(missing_ok=True)
                    if not any(page.strip() for page in pages):
                        raise ValueError("No text could be extracted; scanned PDF OCR is not configured")
                    chunks = _structural_chunks(pages)
                    vectors = None
                    embedding_error = None
                    try:
                        vectors = await _embed_in_batches([chunk["content"] for chunk in chunks])
                        if vectors is None:
                            embedding_error = "Embedding provider is not configured or returned incomplete vectors"
                    except httpx.HTTPError:
                        raise
                    except ValueError as exc:
                        embedding_error = str(exc)[:1000]

                    semantic_indexed = _has_complete_embeddings(vectors, len(chunks))

                    metadata = row["metadata"] or {}
                    for index, chunk in enumerate(chunks):
                        vector = "[" + ",".join(str(float(value)) for value in vectors[index]) + "]" if vectors and index < len(vectors) else None
                        filters = metadata.get("filters", {})
                        chunk_metadata = {**metadata, **(filters if isinstance(filters, dict) else {})}
                        await session.execute(text("""
                            INSERT INTO chunks(id,document_id,version_id,ordinal,chunk_type,content,page_number,section,metadata,embedding,embedding_model)
                            VALUES(:id,:doc,:version,:ordinal,:kind,:content,:page,:section,CAST(:metadata AS jsonb),CAST(:embedding AS vector),:model)
                            ON CONFLICT(version_id,ordinal) DO UPDATE SET content=EXCLUDED.content,page_number=EXCLUDED.page_number,
                              section=EXCLUDED.section,metadata=EXCLUDED.metadata,
                              embedding=COALESCE(EXCLUDED.embedding,chunks.embedding),
                              embedding_model=COALESCE(EXCLUDED.embedding_model,chunks.embedding_model)
                        """), {"id": uuid4(), "doc": document_id, "version": row["version_id"], "ordinal": chunk["ordinal"],
                              "kind": chunk["chunk_type"], "content": chunk["content"], "page": chunk["page_number"],
                              "section": chunk["section"], "metadata": json.dumps(chunk_metadata), "embedding": vector,
                              "model": settings.embedding_model if vector else None})
                    await session.execute(text("UPDATE processing_jobs SET stage='structuring' WHERE id=:job"), {"job": processing_job_id})

                    if row["doc_type"] == "notice":
                        first = next((line.strip() for page in pages for line in page.splitlines() if line.strip()), row["filename"])
                        candidates = _notice_candidates(pages)
                        action_candidates = candidates["action_candidates"]
                        # Preserve extracted dates as candidates. Their position in a document
                        # does not establish whether they are issue, effective, or expiry dates.
                        await session.execute(text("""
                            UPDATE documents SET metadata=jsonb_set(COALESCE(metadata,'{}'::jsonb),
                              '{unverified_extractions}',CAST(:candidates AS jsonb),true) WHERE id=:doc
                        """), {"doc": document_id, "candidates": json.dumps(candidates)})
                        await session.execute(text("""
                            INSERT INTO notices(id,document_id,title,issue_date,effective_date,audience_scope)
                            VALUES(:id,:doc,:title,:issue,:effective,CAST(:audience AS jsonb)) ON CONFLICT(document_id) DO NOTHING
                        """), {"id": uuid4(), "doc": document_id, "title": first[:500],
                              "issue": None, "effective": None,
                              "audience": json.dumps(metadata.get("audience_scope", {}))})
                        notice_id = (await session.execute(text("SELECT id FROM notices WHERE document_id=:doc"), {"doc": document_id})).scalar_one()
                        for candidate in action_candidates:
                            await session.execute(text("""
                                INSERT INTO notice_actions(id,notice_id,action_description,deadline_verified)
                                SELECT :id,:notice,:description,false WHERE NOT EXISTS(
                                  SELECT 1 FROM notice_actions WHERE notice_id=:notice AND action_description=:description)
                            """), {"id": uuid4(), "notice": notice_id, "description": candidate})
                    elif row["doc_type"] == "pyq":
                        await session.execute(text("""
                            INSERT INTO pyq_papers(id,document_id,subject_code,subject_name,branch,regulation_year,academic_year,exam_type,semester)
                            VALUES(:id,:doc,:code,:name,:branch,:regulation,:year,:exam,:semester) ON CONFLICT(document_id) DO NOTHING
                        """), {"id": uuid4(), "doc": document_id, "code": metadata.get("subject_code"),
                              "name": metadata.get("subject_name"), "branch": metadata.get("branch"),
                              "regulation": metadata.get("regulation_year"), "year": metadata.get("academic_year"),
                              "exam": metadata.get("exam_type"), "semester": metadata.get("semester")})
                        paper_id = (await session.execute(text("SELECT id FROM pyq_papers WHERE document_id=:doc"), {"doc": document_id})).scalar_one()
                        extracted = _questions(pages)
                        question_vectors = None
                        if extracted:
                            try:
                                question_vectors = await _embed_in_batches([question["question_text"] for question in extracted])
                                if not _has_complete_embeddings(question_vectors, len(extracted)):
                                    semantic_indexed = False
                                    embedding_error = embedding_error or "Embedding provider returned no complete PYQ vectors"
                            except httpx.HTTPError:
                                raise
                            except ValueError as exc:
                                semantic_indexed = False
                                embedding_error = str(exc)[:1000]
                        for index, question in enumerate(extracted):
                            vector = "[" + ",".join(str(float(value)) for value in question_vectors[index]) + "]" if question_vectors and index < len(question_vectors) else None
                            await session.execute(text("""
                                INSERT INTO pyq_questions(id,paper_id,question_number,question_text,marks,page_number,topic_tag,unit_number,is_or_alternative,embedding,embedding_model)
                                VALUES(:id,:paper,:number,:content,:marks,:page,:topic,:unit,:or_alt,CAST(:embedding AS vector),:model)
                                ON CONFLICT (paper_id,(COALESCE(question_number,'')),(COALESCE(sub_question,'')),
                                            (COALESCE(page_number,0)),(md5(question_text)))
                                DO UPDATE SET embedding=COALESCE(EXCLUDED.embedding,pyq_questions.embedding),
                                              embedding_model=COALESCE(EXCLUDED.embedding_model,pyq_questions.embedding_model)
                            """), {"id": uuid4(), "paper": paper_id, "number": question["question_number"],
                                  "content": question["question_text"], "marks": question["marks"], "page": question["page_number"],
                                  "topic": question["topic_tag"], "unit": question["unit_number"],
                                  "or_alt": question["is_or_alternative"], "embedding": vector,
                                  "model": settings.embedding_model if vector else None})

                    chunk_vectors_complete = (await session.execute(text("""
                        SELECT count(*) > 0 AND bool_and(embedding IS NOT NULL)
                        FROM chunks WHERE version_id=:version
                    """), {"version": row["version_id"]})).scalar_one()
                    questions_vectors_complete = True
                    if row["doc_type"] == "pyq":
                        questions_vectors_complete = (await session.execute(text("""
                            SELECT count(*) = 0 OR bool_and(embedding IS NOT NULL)
                            FROM pyq_questions q JOIN pyq_papers p ON p.id=q.paper_id
                            WHERE p.document_id=:document
                        """), {"document": document_id})).scalar_one()
                    semantic_indexed = bool(chunk_vectors_complete and questions_vectors_complete)
                    final_status = "indexed" if semantic_indexed else "text_extracted"
                    final_error_code = None if semantic_indexed else "EMBEDDING_FAILED"
                    final_error = None if semantic_indexed else (embedding_error or "Semantic indexing did not produce embeddings")
                    await session.execute(text("UPDATE documents SET status=:status,error_code=:code,error_message=:error,updated_at=now() WHERE id=:id"),
                        {"status": final_status, "code": final_error_code, "error": final_error, "id": document_id})
                    await session.execute(text("UPDATE processing_jobs SET status=:job_status,stage=:stage,error_code=:code,error_message=:error,finished_at=now() WHERE id=:job"),
                        {"job_status": "completed" if semantic_indexed else "failed",
                         "stage": "complete" if semantic_indexed else "embedding", "code": final_error_code,
                         "error": final_error, "job": processing_job_id})
                    await session.execute(text("INSERT INTO audit_log(id,action,entity_type,entity_id,context) VALUES(:id,'document.ingested','document',:doc,CAST(:context AS jsonb))"), {"id": uuid4(), "doc": document_id, "context": json.dumps({"pages": len(pages), "chunks": len(chunks), "processing_job_id": str(processing_job_id), "text_extracted": True, "semantic_indexed": semantic_indexed})})
                    await session.commit()
                    return {"status": final_status, "pages": len(pages), "chunks": len(chunks),
                            "semantic_indexed": semantic_indexed, "processing_job_id": str(processing_job_id)}
                except Exception as exc:
                    await session.rollback()
                    message = str(exc)[:2000]
                    attempts = await session.scalar(
                        text("SELECT attempts FROM processing_jobs WHERE id=:job"),
                        {"job": processing_job_id},
                    )
                    if is_retryable_error(exc) and attempts is not None and attempts < MAX_PROCESSING_ATTEMPTS:
                        delay = await _schedule_ingestion_retry(
                            session, document_id, processing_job_id, message, attempts
                        )
                        return {"status": "retrying", "attempt": attempts, "retry_after_seconds": delay,
                                "processing_job_id": str(processing_job_id)}
                    await session.execute(text("UPDATE documents SET status='failed',error_code='INGESTION_FAILED',error_message=:error,updated_at=now() WHERE id=:id"), {"error": message, "id": document_id})
                    await session.execute(text("UPDATE processing_jobs SET status='failed',stage='failed',error_code='INGESTION_FAILED',error_message=:error,finished_at=now() WHERE id=:job"), {"error": message, "job": processing_job_id})
                    await session.commit()
                    return {"status": "failed", "error": message[:500], "processing_job_id": str(processing_job_id)}
        finally:
            try:
                await lock_connection.execute(text("SELECT pg_advisory_unlock(CAST(:key AS bigint))"), {"key": lock_key})
                await lock_connection.commit()
            except Exception:
                await lock_connection.invalidate()


def process_document(document_id: str, processing_job_id: str | None = None) -> dict:
    job_uuid = UUID(processing_job_id) if processing_job_id else None
    return asyncio.run(_process(UUID(document_id), job_uuid))
