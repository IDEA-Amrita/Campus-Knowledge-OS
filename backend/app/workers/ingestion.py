"""RQ ingestion job for text extraction, chunking, and basic domain records."""
import asyncio
import hashlib
import json
import logging
from datetime import date
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.services.embedding_budget import take
from app.services.ai import embed_texts
from app.services.document_storage import DocumentStorage
from app.workers.retry_policy import MAX_PROCESSING_ATTEMPTS, is_retryable_error, retry_delay
from processing.curriculum.chunker import chunk_pages
from processing.curriculum.extractor import ExtractedDocument, extract_document
from processing.curriculum.parser import ParsedCurriculum, parse_curriculum
from processing.notices.candidates import notice_candidates
from processing.pyq.parser import parse_paper_metadata, parse_questions
from processing.timetable import describe_timetable, parse_timetable

logger = logging.getLogger("campus_os.ingestion")
# Larger documents get their vectors from the background loop, which respects provider quotas.
INLINE_EMBEDDING_LIMIT = 100
CAMPUS_PASSAGE_CHARACTERS = 1800


def _notice_candidates(pages: list[str]) -> dict:
    return notice_candidates(pages)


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


def _embedding_failure(error: Exception, previous_attempts: int) -> str:
    """Retry transient provider errors; on the last attempt keep the extracted text."""
    if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 429:
        return "The AI provider's quota is used up for now. Meaning-based search will be added in the background"
    if is_retryable_error(error) and previous_attempts + 1 < MAX_PROCESSING_ATTEMPTS:
        raise error
    if isinstance(error, httpx.HTTPStatusError):
        return f"Embedding provider returned HTTP {error.response.status_code}"
    return str(error)[:1000] or "Embedding provider could not be reached"


def _safe_message(error: Exception) -> str:
    """A message for administrators, without SQL, document text, or provider payloads."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"A remote service returned HTTP {error.response.status_code}"
    if isinstance(error, (ValueError, FileNotFoundError, httpx.TransportError)):
        return str(error)[:500] or type(error).__name__
    return f"Processing failed ({type(error).__name__}). See the worker log"


def _vector(value: list[float] | None) -> str | None:
    return "[" + ",".join(str(float(item)) for item in value) + "]" if value is not None else None


def _extract(path, content_type: str, doc_type: str, title: str = "",
             is_timetable: bool = False) -> tuple[ExtractedDocument, list[dict], ParsedCurriculum | None, list[dict]]:
    """CPU-bound extraction and parsing, run outside the event loop."""
    settings = get_settings()
    document = extract_document(path, content_type, with_tables=doc_type == "curriculum",
                                with_layout=doc_type in {"campus", "notice"}, ocr=settings.ocr_enabled,
                                ocr_language=settings.ocr_language, ocr_max_pages=settings.ocr_max_pages,
                                max_pages=settings.max_document_pages)
    curriculum = parse_curriculum(document.rows, document.tables) if doc_type == "curriculum" else None
    # Visual rows keep a course's code, name, and credits on one searchable line.
    classes = parse_timetable(document.layout_tables) if is_timetable else []
    if doc_type == "campus":
        content = [describe_timetable(classes, document.layout_tables)] if classes else document.layout
        chunks = chunk_pages(content, CAMPUS_PASSAGE_CHARACTERS)
        # Tables and lists rarely say what they are about, so each passage carries the title.
        chunks = [{**chunk, "content": f"{title}\n{chunk['content']}" if title else chunk["content"]} for chunk in chunks]
    else:
        chunks = chunk_pages(document.rows if doc_type == "curriculum" else document.layout or document.pages)
    return document, chunks, curriculum, classes


async def _store_timetable(session, document_id: UUID, metadata: dict, classes: list[dict]) -> None:
    await session.execute(text("DELETE FROM timetable_entries WHERE document_id=:doc"), {"doc": document_id})
    for entry in classes:
        await session.execute(text("""
            INSERT INTO timetable_entries(id,title,course_code,department_code,cohort,semester,weekday,starts_at,ends_at,room,document_id)
            VALUES(:id,:title,:course_code,:department,:cohort,:semester,:weekday,:starts_at,:ends_at,:room,:doc)
        """), {**entry, "id": uuid4(), "doc": document_id, "department": metadata.get("department_code"),
               "cohort": metadata.get("cohort"), "semester": metadata.get("semester")})


async def _store_curriculum(session, document_id: UUID, metadata: dict, curriculum: ParsedCurriculum) -> dict:
    """Upsert parsed courses as unverified rows. Verified rows are never overwritten."""
    department, regulation = metadata.get("department_code"), metadata.get("regulation_year")
    summary = {"courses": len(curriculum.courses), "skipped_rows": curriculum.skipped_rows, "stored": 0}
    if not department or not regulation:
        summary["note"] = "Set department_code and regulation_year on this document to create course records"
        return summary
    # Rows an earlier read produced and this one does not are misreadings, unless someone verified them.
    summary["removed"] = await session.scalar(text("SELECT remove_stale_courses(:doc,CAST(:codes AS text[]))"),
                                              {"doc": document_id, "codes": list(curriculum.courses)})
    for course in curriculum.courses.values():
        course_id = (await session.execute(text("""
            INSERT INTO curriculum_courses(id,document_id,course_code,course_name,lecture_hours,tutorial_hours,
              practical_hours,credits,course_type,semester,regulation_year,department_code,elective_group_id,
              prerequisites_raw,prerequisites_page,source_page,verified)
            VALUES(:id,:doc,:course_code,:course_name,:lecture_hours,:tutorial_hours,:practical_hours,:credits,
              :course_type,:semester,:regulation,:department,:elective_group_id,:prerequisites_raw,
              :prerequisites_page,:source_page,false)
            ON CONFLICT(course_code,regulation_year,department_code,document_id) DO UPDATE SET
              course_name=EXCLUDED.course_name,lecture_hours=EXCLUDED.lecture_hours,
              tutorial_hours=EXCLUDED.tutorial_hours,practical_hours=EXCLUDED.practical_hours,
              credits=EXCLUDED.credits,course_type=EXCLUDED.course_type,semester=EXCLUDED.semester,
              elective_group_id=EXCLUDED.elective_group_id,prerequisites_raw=EXCLUDED.prerequisites_raw,
              prerequisites_page=EXCLUDED.prerequisites_page,
              source_page=EXCLUDED.source_page
            WHERE NOT curriculum_courses.verified
            RETURNING id
        """), {**{key: value for key, value in course.items() if key not in {"units", "prerequisites"}},
               "id": uuid4(), "doc": document_id, "regulation": regulation, "department": department})).scalar_one_or_none()
        if course_id is None:
            continue
        summary["stored"] += 1
        await session.execute(text("DELETE FROM course_prerequisites WHERE course_id=:id"), {"id": course_id})
        for code in course["prerequisites"]:
            await session.execute(text("INSERT INTO course_prerequisites(id,course_id,prerequisite_code) VALUES(:id,:course,:code)"),
                                  {"id": uuid4(), "course": course_id, "code": code})
        await session.execute(text("DELETE FROM course_units WHERE course_id=:id"), {"id": course_id})
        for unit in course["units"]:
            await session.execute(text("""
                INSERT INTO course_units(id,course_id,unit_number,title,content,source_page)
                VALUES(:id,:course,:unit_number,:title,:content,:source_page)
            """), {**unit, "id": uuid4(), "course": course_id})
    return summary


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
                    SELECT id,status,attempts FROM processing_jobs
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
                        document_metadata = row["metadata"] or {}
                        extracted_document, chunks, curriculum, classes = await asyncio.to_thread(
                            _extract, file_path, row["content_type"], row["doc_type"], str(document_metadata.get("title") or ""),
                            document_metadata.get("category") == "timetables")
                    finally:
                        if temporary_file:
                            file_path.unlink(missing_ok=True)
                    pages = extracted_document.pages
                    vectors = None
                    embedding_error = None
                    try:
                        if settings.active_ai_provider != "none" and (len(chunks) > INLINE_EMBEDDING_LIMIT or not await take(len(chunks))):
                            embedding_error = "Meaning-based search is being added in the background"
                        else:
                            vectors = await _embed_in_batches([chunk["content"] for chunk in chunks])
                        if vectors is None and embedding_error is None:
                            embedding_error = "Embedding provider is not configured or returned incomplete vectors"
                    except (httpx.HTTPError, ValueError) as exc:
                        embedding_error = _embedding_failure(exc, job["attempts"])

                    semantic_indexed = _has_complete_embeddings(vectors, len(chunks))

                    metadata = row["metadata"] or {}
                    filters = metadata.get("filters")
                    # Internal bookkeeping stays on the document, not on every chunk.
                    chunk_metadata = {key: value for key, value in {**metadata, **(filters if isinstance(filters, dict) else {})}.items()
                                      if key not in {"filters", "extraction", "source", "unverified_extractions"}}
                    # A reprocessed version may produce fewer chunks than before.
                    await session.execute(text("DELETE FROM chunks WHERE version_id=:version AND ordinal>=:count"),
                                          {"version": row["version_id"], "count": len(chunks)})
                    for index, chunk in enumerate(chunks):
                        vector = _vector(vectors[index]) if semantic_indexed else None
                        if chunk["page_number"] in extracted_document.ocr_pages:
                            metadata_for_chunk = {**chunk_metadata, "ocr": True}
                        else:
                            metadata_for_chunk = chunk_metadata
                        await session.execute(text("""
                            INSERT INTO chunks(id,document_id,version_id,ordinal,chunk_type,content,page_number,section,metadata,embedding,embedding_model)
                            VALUES(:id,:doc,:version,:ordinal,:kind,:content,:page,:section,CAST(:metadata AS jsonb),CAST(:embedding AS vector),:model)
                            ON CONFLICT(version_id,ordinal) DO UPDATE SET content=EXCLUDED.content,page_number=EXCLUDED.page_number,
                              section=EXCLUDED.section,metadata=EXCLUDED.metadata,chunk_type=EXCLUDED.chunk_type,
                              embedding=CASE WHEN EXCLUDED.embedding IS NOT NULL THEN EXCLUDED.embedding
                                             WHEN chunks.content=EXCLUDED.content THEN chunks.embedding END,
                              embedding_model=CASE WHEN EXCLUDED.embedding IS NOT NULL THEN EXCLUDED.embedding_model
                                                   WHEN chunks.content=EXCLUDED.content THEN chunks.embedding_model END
                        """), {"id": uuid4(), "doc": document_id, "version": row["version_id"], "ordinal": chunk["ordinal"],
                              "kind": chunk["chunk_type"], "content": chunk["content"], "page": chunk["page_number"],
                              "section": chunk["section"], "metadata": json.dumps(metadata_for_chunk), "embedding": vector,
                              "model": settings.active_embedding_model if vector else None})
                    await session.execute(text("UPDATE processing_jobs SET stage='structuring' WHERE id=:job"), {"job": processing_job_id})

                    curriculum_summary = None
                    if row["doc_type"] == "notice":
                        first = next((line.strip() for page in pages for line in page.splitlines() if line.strip()), row["filename"])
                        candidates = _notice_candidates(pages)
                        # Everything extracted stays a candidate until an administrator verifies it.
                        await session.execute(text("""
                            UPDATE documents SET metadata=jsonb_set(COALESCE(metadata,'{}'::jsonb),
                              '{unverified_extractions}',CAST(:candidates AS jsonb),true) WHERE id=:doc
                        """), {"doc": document_id, "candidates": json.dumps(candidates)})
                        await session.execute(text("""
                            INSERT INTO notices(id,document_id,title,audience_scope,issue_date)
                            VALUES(:id,:doc,:title,CAST(:audience AS jsonb),:issued) ON CONFLICT(document_id) DO NOTHING
                        """), {"id": uuid4(), "doc": document_id, "title": str(metadata.get("title") or first)[:500],
                              "audience": json.dumps(metadata.get("audience_scope") or {}),
                              # The date the source lists beside the notice; an administrator still confirms it.
                              "issued": date.fromisoformat(published) if (published := (metadata.get("source") or {}).get("published_on")) else None})
                        notice = (await session.execute(text("SELECT id,review_status FROM notices WHERE document_id=:doc"),
                                                        {"doc": document_id})).mappings().one()
                        # Reprocessing must not add candidates to a notice that was already reviewed.
                        for action in candidates["actions"] if notice["review_status"] == "pending" else []:
                            await session.execute(text("""
                                INSERT INTO notice_actions(id,notice_id,action_description,deadline,deadline_verified)
                                VALUES(:id,:notice,:description,:deadline,false)
                                ON CONFLICT (notice_id,(regexp_replace(lower(btrim(action_description)), '[[:space:]]+', ' ', 'g')))
                                DO UPDATE SET deadline=EXCLUDED.deadline WHERE NOT notice_actions.deadline_verified
                            """), {"id": uuid4(), "notice": notice["id"], "description": action["description"],
                                  "deadline": date.fromisoformat(action["deadline"]) if action["deadline"] else None})
                    elif metadata.get("category") == "timetables":
                        await _store_timetable(session, document_id, metadata, classes)
                    elif row["doc_type"] == "curriculum":
                        curriculum_summary = await _store_curriculum(session, document_id, metadata, curriculum)
                    elif row["doc_type"] == "pyq":
                        # Values entered by the uploader win over values read from the paper header.
                        detected = parse_paper_metadata(pages)
                        paper = {key: metadata.get(key) or value for key, value in detected.items()}
                        await session.execute(text("""
                            INSERT INTO pyq_papers(id,document_id,subject_code,subject_name,branch,regulation_year,academic_year,exam_type,semester)
                            VALUES(:id,:doc,:code,:name,:branch,:regulation,:year,:exam,:semester) ON CONFLICT(document_id) DO NOTHING
                        """), {"id": uuid4(), "doc": document_id, "code": paper["subject_code"], "name": paper["subject_name"],
                              "branch": metadata.get("branch") or metadata.get("department_code"),
                              "regulation": metadata.get("regulation_year"), "year": paper["academic_year"],
                              "exam": paper["exam_type"], "semester": paper["semester"]})
                        paper_id = (await session.execute(text("SELECT id FROM pyq_papers WHERE document_id=:doc"), {"doc": document_id})).scalar_one()
                        if metadata.get("pyq_reviewed"):
                            # An administrator entered these questions; only refresh their vectors.
                            extracted = [dict(item) for item in (await session.execute(text("""
                                SELECT question_number,sub_question,question_text,marks,page_number,topic_tag,unit_number,is_or_alternative
                                FROM pyq_questions WHERE paper_id=:paper
                            """), {"paper": paper_id})).mappings().all()]
                        else:
                            extracted = parse_questions(pages)
                        # Remove rows this extraction no longer produces, so a reprocess leaves no stale questions.
                        await session.execute(text("""
                            DELETE FROM pyq_questions WHERE paper_id=:paper AND md5(question_text)<>ALL(
                              SELECT md5(value) FROM unnest(CAST(:texts AS text[])) AS value)
                        """), {"paper": paper_id, "texts": [question["question_text"] for question in extracted]})
                        question_vectors = None
                        if extracted:
                            try:
                                if settings.active_ai_provider == "none" or await take(len(extracted)):
                                    question_vectors = await _embed_in_batches([question["question_text"] for question in extracted])
                                if not _has_complete_embeddings(question_vectors, len(extracted)):
                                    semantic_indexed = False
                                    embedding_error = embedding_error or "Embedding provider returned no complete PYQ vectors"
                            except (httpx.HTTPError, ValueError) as exc:
                                semantic_indexed = False
                                embedding_error = _embedding_failure(exc, job["attempts"])
                        for index, question in enumerate(extracted):
                            vector = _vector(question_vectors[index]) if question_vectors and index < len(question_vectors) else None
                            await session.execute(text("""
                                INSERT INTO pyq_questions(id,paper_id,question_number,sub_question,question_text,marks,page_number,topic_tag,unit_number,is_or_alternative,embedding,embedding_model)
                                VALUES(:id,:paper,:number,:sub,:content,:marks,:page,:topic,:unit,:or_alt,CAST(:embedding AS vector),:model)
                                ON CONFLICT (paper_id,(COALESCE(question_number,'')),(COALESCE(sub_question,'')),
                                            (COALESCE(page_number,0)),(md5(question_text)))
                                DO UPDATE SET embedding=COALESCE(EXCLUDED.embedding,pyq_questions.embedding),
                                              embedding_model=COALESCE(EXCLUDED.embedding_model,pyq_questions.embedding_model)
                            """), {"id": uuid4(), "paper": paper_id, "number": question["question_number"], "sub": question["sub_question"],
                                  "content": question["question_text"], "marks": question["marks"], "page": question["page_number"],
                                  "topic": question["topic_tag"], "unit": question["unit_number"],
                                  "or_alt": question["is_or_alternative"], "embedding": vector,
                                  "model": settings.active_embedding_model if vector else None})

                    chunk_vectors_complete = (await session.execute(text("""
                        SELECT count(*) > 0 AND bool_and(embedding IS NOT NULL AND embedding_model=:model)
                        FROM chunks WHERE version_id=:version
                    """), {"version": row["version_id"], "model": settings.active_embedding_model})).scalar_one()
                    questions_vectors_complete = True
                    if row["doc_type"] == "pyq":
                        questions_vectors_complete = (await session.execute(text("""
                            SELECT count(*) = 0 OR bool_and(embedding IS NOT NULL AND embedding_model=:model)
                            FROM pyq_questions q JOIN pyq_papers p ON p.id=q.paper_id
                            WHERE p.document_id=:document
                        """), {"document": document_id, "model": settings.active_embedding_model})).scalar_one()
                    semantic_indexed = bool(chunk_vectors_complete and questions_vectors_complete)
                    # What an administrator should look at before relying on this document.
                    extraction = {"pages": len(pages), "chunks": len(chunks), "ocr_pages": extracted_document.ocr_pages,
                                  "unreadable_pages": extracted_document.unreadable_pages,
                                  "questions": len(extracted) if row["doc_type"] == "pyq" else None,
                                  "curriculum": curriculum_summary,
                                  "classes": len(classes) if metadata.get("category") == "timetables" else None}
                    await session.execute(text("""
                        UPDATE documents SET metadata=jsonb_set(COALESCE(metadata,'{}'::jsonb),'{extraction}',CAST(:value AS jsonb),true)
                        WHERE id=:id
                    """), {"id": document_id, "value": json.dumps({key: value for key, value in extraction.items() if value is not None})})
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
                    logger.exception("Ingestion failed for processing job %s", processing_job_id)
                    message = _safe_message(exc)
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

    async def run() -> dict:
        try:
            return await _process(UUID(document_id), job_uuid)
        finally:
            # Each job has its own event loop, and pooled connections cannot outlive it.
            await engine.dispose()

    return asyncio.run(run())
