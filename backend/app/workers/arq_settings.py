import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from typing import Any, ClassVar

import structlog
from arq import func
from arq.connections import RedisSettings

from app.api.v1.health import WORKER_HEARTBEAT
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services import vocabulary
from app.services.document_service import close_pool, requeue_waiting, scan_inbox, summarise_waiting
from app.services.mail_service import check_mail
from app.services.sync_service import sync_if_due
from app.workers.tasks import ingest_document

log = structlog.get_logger()


async def every(seconds: float, action: Callable[[dict[str, Any]], Awaitable[None]], ctx: dict[str, Any]) -> None:
    """Runs beside the jobs. As a cron job it would wait for a free slot, which can take hours during a big import."""
    while True:
        try:
            await action(ctx)
        except Exception:
            log.exception("periodic_task_failed", task=action.__name__)
        await asyncio.sleep(seconds)


async def heartbeat(ctx: dict[str, Any]) -> None:
    await ctx["redis"].set(WORKER_HEARTBEAT, "1", ex=90)


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging()
    # Fresh processes now and then, because the PDF library keeps memory.
    ctx["executor"] = ProcessPoolExecutor(
        get_settings().extraction_processes, mp_context=get_context("spawn"), max_tasks_per_child=20
    )
    ctx["periodic"] = [
        asyncio.create_task(every(30, heartbeat, ctx)),
        asyncio.create_task(every(60, requeue_waiting, ctx)),
        # Windows does not tell a container about new files in a shared folder, so the folder is looked at.
        asyncio.create_task(every(4, scan_inbox, ctx)),
        asyncio.create_task(every(120, summarise_waiting, ctx)),
        asyncio.create_task(every(30, sync_if_due, ctx)),
        asyncio.create_task(every(30, check_mail, ctx)),
        asyncio.create_task(every(6 * 3600, vocabulary.count, ctx)),
    ]


async def shutdown(ctx: dict[str, Any]) -> None:
    for task in ctx["periodic"]:
        task.cancel()
    await asyncio.gather(*ctx["periodic"], return_exceptions=True)
    ctx["executor"].shutdown(cancel_futures=True)
    await close_pool()


class WorkerSettings:
    # keep_result=0, so a document can be queued again as soon as its job ends.
    functions: ClassVar[list[Any]] = [func(ingest_document, keep_result=0, timeout=3600, max_tries=3)]
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = get_settings().extraction_processes + 1
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
