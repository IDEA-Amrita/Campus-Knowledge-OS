"""Periodically dispatch durable ingestion outbox rows to Redis/RQ."""
import asyncio
import logging
from uuid import UUID

from redis import Redis
from rq import Queue
from rq.exceptions import DuplicateJobError, NoSuchJobError
from rq.job import Job
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import engine
from app.services.document_storage import DocumentStorage
from app.workers.retry_policy import MAX_PROCESSING_ATTEMPTS, retry_delay

logger = logging.getLogger("campus_os.ingestion_recovery")
QUEUE_NAME = "campus-os-ingestion"
POLL_SECONDS = 2
PENDING_RECHECK_SECONDS = 120
PROCESSING_STALE_SECONDS = 900
# Long curricula and scans need minutes. Must stay below the stale limit.
JOB_TIMEOUT_SECONDS = 840


def _enqueue(connection: Redis, document_id: UUID, processing_job_id: UUID) -> None:
    queue = Queue(QUEUE_NAME, connection=connection)
    rq_job_id = f"ingestion-{processing_job_id}"
    try:
        queue.enqueue(
            "app.workers.ingestion.process_document",
            str(document_id),
            str(processing_job_id),
            job_id=rq_job_id,
            job_timeout=JOB_TIMEOUT_SECONDS,
            unique=True,
        )
        return
    except DuplicateJobError:
        # A dispatcher can crash after Redis accepts the job but before its
        # database transaction marks the outbox row dispatched. Reuse that job.
        pass

    try:
        existing = Job.fetch(rq_job_id, connection=connection)
    except NoSuchJobError:
        queue.enqueue(
            "app.workers.ingestion.process_document",
            str(document_id),
            str(processing_job_id),
            job_id=rq_job_id,
            job_timeout=JOB_TIMEOUT_SECONDS,
            unique=True,
        )
        return

    state = existing.get_status(refresh=True)
    state = getattr(state, "value", state)
    if state in {"failed", "finished", "stopped", "canceled"}:
        # The database still says pending/processing, so a terminal RQ job
        # cannot complete this processing job. Recreate it under the same ID.
        existing.delete()
        queue.enqueue(
            "app.workers.ingestion.process_document",
            str(document_id),
            str(processing_job_id),
            job_id=rq_job_id,
            job_timeout=JOB_TIMEOUT_SECONDS,
            unique=True,
        )


async def dispatch_once() -> int:
    """Dispatch due rows and periodically recover lost/stuck RQ deliveries."""
    settings = get_settings()
    redis_connection = Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=3,
        socket_timeout=5,
    )
    dispatched = 0
    try:
        async with engine.begin() as db:
            # A worker can disappear while a job is marked processing. Once
            # its attempt budget is exhausted, close the database state instead
            # of endlessly re-enqueueing the same lost job.
            await db.execute(text("""
                WITH exhausted AS (
                  UPDATE processing_jobs j
                  SET status='failed',stage='failed',error_code='RETRY_EXHAUSTED',
                      error_message='Ingestion retry limit reached',finished_at=now()
                  WHERE j.status='processing' AND j.attempts>=:max_attempts
                    AND j.started_at<=now()-make_interval(secs=>:stale_after)
                  RETURNING j.document_id
                )
                UPDATE documents d SET status='failed',error_code='RETRY_EXHAUSTED',
                  error_message='Ingestion retry limit reached',updated_at=now()
                FROM exhausted WHERE d.id=exhausted.document_id AND d.status='processing'
            """), {"max_attempts": MAX_PROCESSING_ATTEMPTS, "stale_after": PROCESSING_STALE_SECONDS})
            rows = (await db.execute(text("""
                SELECT o.processing_job_id, j.document_id, o.attempts
                FROM ingestion_outbox o
                JOIN processing_jobs j ON j.id=o.processing_job_id
                WHERE j.status IN ('pending','processing')
                  AND (
                    (o.dispatched_at IS NULL AND o.available_at <= now())
                    OR (j.status='pending' AND o.dispatched_at <= now() - make_interval(secs => :pending_recheck))
                    OR (j.status='processing'
                        AND j.started_at <= now() - make_interval(secs => :stale_after)
                        AND o.dispatched_at <= now() - make_interval(secs => :stale_after))
                  )
                ORDER BY o.available_at, o.created_at
                LIMIT 50
                FOR UPDATE OF o SKIP LOCKED
            """), {"pending_recheck": PENDING_RECHECK_SECONDS,
                  "stale_after": PROCESSING_STALE_SECONDS})).mappings().all()

            for row in rows:
                try:
                    await asyncio.to_thread(
                        _enqueue,
                        redis_connection,
                        row["document_id"],
                        row["processing_job_id"],
                    )
                    await db.execute(text("""
                        UPDATE ingestion_outbox
                        SET dispatched_at=now(), attempts=attempts+1, last_error=NULL
                        WHERE processing_job_id=:job
                    """), {"job": row["processing_job_id"]})
                    dispatched += 1
                except Exception as exc:
                    delay = retry_delay(row["attempts"] + 1)
                    await db.execute(text("""
                        UPDATE ingestion_outbox
                        SET attempts=attempts+1,
                            available_at=now() + make_interval(secs => :delay),
                            last_error=:error
                        WHERE processing_job_id=:job
                    """), {"job": row["processing_job_id"], "delay": delay,
                          "error": str(exc)[:2000]})
                    logger.warning("Could not dispatch processing job %s; retrying in %s seconds",
                                   row["processing_job_id"], delay, exc_info=True)
    finally:
        redis_connection.close()
    return dispatched


async def cleanup_storage_once() -> int:
    """Retry unreferenced storage deletes queued after failed upload commits."""
    settings = get_settings()
    storage = DocumentStorage(settings)
    cleaned = 0
    async with engine.begin() as db:
        rows = (await db.execute(text("""
            SELECT storage_key,attempts FROM storage_cleanup_outbox
            WHERE available_at<=now()
            ORDER BY available_at,created_at
            LIMIT 50 FOR UPDATE SKIP LOCKED
        """))).mappings().all()
        for row in rows:
            key = row["storage_key"].strip()
            lock_key = int.from_bytes(bytes.fromhex(key)[:8], "big", signed=True)
            await db.execute(text("SELECT pg_advisory_xact_lock(CAST(:key AS bigint))"), {"key": lock_key})
            referenced = await db.scalar(text("SELECT EXISTS(SELECT 1 FROM documents WHERE storage_key=:key)"), {"key": key})
            if referenced:
                await db.execute(text("DELETE FROM storage_cleanup_outbox WHERE storage_key=:key"), {"key": key})
                continue
            try:
                await storage.delete_file(key)
                await db.execute(text("DELETE FROM storage_cleanup_outbox WHERE storage_key=:key"), {"key": key})
                cleaned += 1
            except Exception:
                delay = retry_delay(row["attempts"] + 1)
                await db.execute(text("""
                    UPDATE storage_cleanup_outbox
                    SET attempts=attempts+1,available_at=now()+make_interval(secs=>:delay),
                        last_error='Storage deletion failed; retry scheduled'
                    WHERE storage_key=:key
                """), {"key": key, "delay": delay})
                logger.exception("Could not delete unreferenced document object %s", key)
    return cleaned


async def run_recovery_loop(stop_event: asyncio.Event) -> None:
    """Run until the application lifespan asks the dispatcher to stop."""
    from app.workers.sources import enqueue_due_syncs  # The source worker imports this module.

    while not stop_event.is_set():
        try:
            await cleanup_storage_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Storage cleanup recovery cycle failed")
        try:
            await dispatch_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ingestion outbox dispatch cycle failed")
        try:
            await enqueue_due_syncs()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Source schedule cycle failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=POLL_SECONDS)
        except TimeoutError:
            pass
