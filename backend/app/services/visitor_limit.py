"""Per-address limit on questions from visitors, because each may cost an AI call."""
import logging

from fastapi import HTTPException, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

logger = logging.getLogger("campus_os.visitor_limit")
WINDOW_SECONDS = 60


async def limit_visitor(request: Request) -> None:
    settings = get_settings()
    address = request.client.host if request.client else "unknown"
    connection = Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
    try:
        async with connection.pipeline(transaction=True) as pipe:
            count, _ = await pipe.incr(key := f"campus-os:visitor:{address}").expire(key, WINDOW_SECONDS, nx=True).execute()
    except RedisError:
        # Reading public sources matters more than the limit during a Redis outage.
        logger.warning("Visitor limit unavailable")
        return
    finally:
        await connection.aclose()
    if count > settings.visitor_questions_per_minute:
        raise HTTPException(429, detail={"code": "TOO_MANY_QUESTIONS", "message": "Too many questions. Wait a minute and try again"},
                            headers={"Retry-After": str(WINDOW_SECONDS)})
