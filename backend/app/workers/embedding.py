"""Add meaning-based search vectors in the background, within the provider's rate limits.

Documents are searchable by keyword as soon as their text is stored. This loop
completes them later, so a small quota delays vectors but never an import.
"""
import asyncio
import logging
import re

import httpx
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import engine
from app.services.ai import embed_texts
from app.services.embedding_budget import take

logger = logging.getLogger("campus_os.embedding")
BATCH = 50
CYCLE_SECONDS = 60
DAILY_PAUSE_SECONDS = 3600

# Prose first. Schedules and courses are found by their exact words, so they can wait.
_PRIORITY = ("CASE WHEN d.doc_type='notice' THEN 0 WHEN d.metadata->>'category' IN ('exams','timetables') THEN 3 "
             "WHEN d.doc_type='campus' THEN 1 WHEN d.doc_type='pyq' THEN 2 ELSE 4 END")
_LATEST = "v.version_number=(SELECT max(o.version_number) FROM document_versions o WHERE o.document_id=v.document_id)"
_TARGETS = {
    "chunks": ("content", "chunks t JOIN document_versions v ON v.id=t.version_id JOIN documents d ON d.id=t.document_id", _LATEST),
    "pyq_questions": ("question_text", "pyq_questions t JOIN pyq_papers p ON p.id=t.paper_id JOIN documents d ON d.id=p.document_id", "true"),
}


def pause_after(error: Exception) -> int:
    """Seconds to wait after a provider failure."""
    if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 429:
        body = error.response.text
        if "PerDay" in body:
            return DAILY_PAUSE_SECONDS
        match = re.search(r"retry in (\d+)", body, re.I)
        return max(CYCLE_SECONDS, int(match[1]) + 5) if match else CYCLE_SECONDS
    return CYCLE_SECONDS * 5


async def embed_pending(limit: int = BATCH) -> int:
    """Embed the next passages and mark documents whose vectors are now complete."""
    settings = get_settings()
    if settings.active_ai_provider == "none" or limit < 1:
        return 0
    model = settings.active_embedding_model
    async with engine.connect() as db:
        # One worker at a time, so parallel API processes do not pay twice for the same text.
        if not await db.scalar(text("SELECT pg_try_advisory_lock(hashtext('campus-os-embedding'))")):
            return 0
        try:
            for table, (column, source, extra) in _TARGETS.items():
                rows = (await db.execute(text(f"""
                    SELECT t.id,t.{column} AS content,d.id AS document_id FROM {source}
                    WHERE d.status='text_extracted' AND {extra} AND (t.embedding IS NULL OR t.embedding_model IS DISTINCT FROM :model)
                    ORDER BY {_PRIORITY},d.created_at DESC,d.id LIMIT :limit
                """), {"model": model, "limit": limit})).mappings().all()
                await db.commit()  # Do not hold a transaction open during the network call.
                if not rows:
                    continue
                if not await take(len(rows)):
                    return 0
                vectors = await embed_texts([row["content"] for row in rows])
                if vectors is None:
                    return 0
                for row, vector in zip(rows, vectors, strict=True):
                    await db.execute(text(f"""
                        UPDATE {table} SET embedding=CAST(:vector AS vector),embedding_model=:model
                        WHERE id=:id AND {column}=:content
                    """), {"vector": "[" + ",".join(map(str, vector)) + "]", "model": model, "id": row["id"], "content": row["content"]})
                await _complete(db, list({row["document_id"] for row in rows}), model)
                await db.commit()
                return len(rows)
            return 0
        finally:
            await db.rollback()
            await db.execute(text("SELECT pg_advisory_unlock(hashtext('campus-os-embedding'))"))
            await db.commit()


async def _complete(db, documents: list, model: str) -> None:
    await db.execute(text(f"""
        UPDATE documents d SET status='indexed',error_code=NULL,error_message=NULL,updated_at=now()
        WHERE d.id=ANY(CAST(:ids AS uuid[])) AND d.status='text_extracted'
          AND NOT EXISTS (SELECT 1 FROM chunks t JOIN document_versions v ON v.id=t.version_id
                          WHERE t.document_id=d.id AND {_LATEST} AND (t.embedding IS NULL OR t.embedding_model IS DISTINCT FROM :model))
          AND NOT EXISTS (SELECT 1 FROM pyq_questions q JOIN pyq_papers p ON p.id=q.paper_id
                          WHERE p.document_id=d.id AND (q.embedding IS NULL OR q.embedding_model IS DISTINCT FROM :model))
    """), {"ids": documents, "model": model})


async def run_embedding_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        wait = CYCLE_SECONDS
        try:
            await embed_pending(min(BATCH, get_settings().embeddings_per_minute))
        except asyncio.CancelledError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            wait = pause_after(exc)
            logger.warning("Background embedding paused for %s seconds (%s)", wait, type(exc).__name__)
        except Exception:
            logger.exception("Background embedding cycle failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait)
        except TimeoutError:
            pass
