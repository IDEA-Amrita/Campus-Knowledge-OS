from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

# After five runs of a statement PostgreSQL may keep one plan for all values. For the searches that plan ignores which
# course is asked for and reads the whole index, which made a study plan take ten seconds. Planning takes half a
# millisecond, and compiling a plan is never worth it for answers this small.
_SETTINGS = {"plan_cache_mode": "force_custom_plan", "jit": "off"}


@lru_cache
def get_engine() -> AsyncEngine:
    url = get_settings().postgres_url.get_secret_value()
    return create_async_engine(url, pool_pre_ping=True, connect_args={"server_settings": _SETTINGS})


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session
