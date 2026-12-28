"""Tests use their own database and Redis number, never the development ones."""

import os
import secrets
from collections.abc import AsyncIterator

TEST_POSTGRES_URL = os.environ.get(
    "TEST_POSTGRES_URL", "postgresql+asyncpg://campusos:campusos_dev_password@127.0.0.1:5432/campusos_test"
)
os.environ.update(
    APP_ENV="test",
    POSTGRES_URL=TEST_POSTGRES_URL,
    REDIS_URL=os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/15"),
    JWT_SECRET_KEY=secrets.token_hex(32),
    INTRANET_SYNC_HOURS="0",
    PAPERS_PER_CHECK="0",
    PAPERS_MATCH="",
    EVENTS_MAIL_USER="",
    EVENTS_MAIL_PASSWORD="",
    CANTEEN_SITE="",  # No test may call another website.
)

import asyncpg
import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from alembic import command
from app.core.database import get_engine, get_sessionmaker
from app.core.redis import get_redis
from app.main import app
from scripts.seed import PASSWORD, seed


async def recreate_database() -> None:
    url = make_url(TEST_POSTGRES_URL)
    assert url.database and url.database.endswith("_test"), "refusing to recreate a database not named *_test"
    connection = await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password, database="postgres"
    )
    await connection.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
    await connection.execute(f'CREATE DATABASE "{url.database}"')
    await connection.close()


@pytest.fixture(scope="session", autouse=True)
async def database() -> AsyncIterator[None]:
    import asyncio

    await recreate_database()
    config = Config("alembic.ini")
    config.set_main_option("script_location", "alembic")
    await asyncio.to_thread(command.upgrade, config, "head")
    await asyncio.to_thread(command.check, config)
    async with get_sessionmaker()() as session:
        await seed(session)
    yield
    await get_engine().dispose()


@pytest.fixture(autouse=True)
async def clean_redis(database: None) -> None:
    await get_redis().flushdb()


@pytest.fixture
async def db(database: None) -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


@pytest.fixture
async def client(database: None) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test/api/v1") as http:
        yield http


@pytest.fixture
def sign_in(client: AsyncClient):
    async def _sign_in(email: str) -> dict:
        response = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        body = response.json()
        return {**body, "headers": {"Authorization": f"Bearer {body['access_token']}"}}

    return _sign_in
