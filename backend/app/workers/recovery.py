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

logger = logging.getLogger("campus_os.ingestion_recovery")
QUEUE_NAME = "campus-os-ingestion"
POLL_SECONDS = 2
RETRY_BASE_SECONDS = 2
RETRY_MAX_SECONDS = 300
PENDING_RECHECK_SECONDS = 120
PROCESSING_STALE_SECONDS = 900


def _enqueue(connection: Redis, document_id: UUID, processing_job_id: UUID) -> None:
    queue = Queue(QUEUE_NAME, connection=connection)
    rq_job_id = f"ingestion-{processing_job_id}"
    try:
        queue.enqueue(
            "app.workers.ingestion.process_document",
            str(document_id),
            str(processing_job_id),
            job_id=rq_job_id,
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
                    delay = min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS ** min(row["attempts"] + 1, 8))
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


async def run_recovery_loop(stop_event: asyncio.Event) -> None:
    """Run until the application lifespan asks the dispatcher to stop."""
    while not stop_event.is_set():
        try:
            await dispatch_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ingestion outbox dispatch cycle failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=POLL_SECONDS)
        except TimeoutError:
            pass
