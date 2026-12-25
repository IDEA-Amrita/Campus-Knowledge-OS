"""Daily limit on passages sent for vectors, so indexing never uses up the quota that questions need."""
from datetime import UTC, datetime, timedelta
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

logger = logging.getLogger("campus_os.embedding_budget")
KEEP_SECONDS = 2 * 86400


async def take(count: int) -> bool:
    """Reserve `count` passages from today's budget, or return False when they do not fit."""
    settings = get_settings()
    if not settings.embeddings_per_day:
        return True
    # Gemini's daily quota restarts at midnight Pacific time.
    key = f"campus-os:embeddings:{(datetime.now(UTC) - timedelta(hours=8)):%Y-%m-%d}"
    connection = Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
    try:
        async with connection.pipeline(transaction=True) as pipe:
            used, _ = await pipe.incrby(key, count).expire(key, KEEP_SECONDS).execute()
        if used <= settings.embeddings_per_day:
            return True
        await connection.decrby(key, count)
        return False
    except RedisError:
        # The provider still enforces its own limit.
        logger.warning("Embedding budget unavailable")
        return True
    finally:
        await connection.aclose()
