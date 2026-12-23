"""Assert the fresh-database migration is visible to the integration-test URL."""
import asyncio
import os

import asyncpg


async def main() -> None:
    database_url = os.environ["TEST_DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)
    connection = await asyncpg.connect(database_url)
    try:
        database = await connection.fetchval("SELECT current_database()")
        revision = await connection.fetchval("SELECT version_num FROM alembic_version")
        has_documents = await connection.fetchval("SELECT to_regclass('public.documents') IS NOT NULL")
        has_vector = await connection.fetchval(
            "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector')"
        )
        print(f"Verified database {database}: revision={revision}, documents={has_documents}, vector={has_vector}")
        if revision != "20261223_0005" or not has_documents or not has_vector:
            raise AssertionError("Fresh database migrations are not visible to TEST_DATABASE_URL")
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(main())
