from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings

from app.api.v1.health import WORKER_HEARTBEAT
from app.core.config import get_settings
from app.core.logging import configure_logging


async def heartbeat(ctx: dict[str, Any]) -> None:
    await ctx["redis"].set(WORKER_HEARTBEAT, "1", ex=90)


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging()
    await heartbeat(ctx)


class WorkerSettings:
    functions: ClassVar[list[Any]] = []
    cron_jobs: ClassVar[list[Any]] = [cron(heartbeat, second={0, 30})]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
