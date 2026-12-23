"""Assert the fresh-database migration is visible to the integration-test URL."""
import asyncio
import os

import asyncpg


async def main() -> None:
    database_url = os.environ["TEST_DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)
    connection = await asyncpg.connect(database_url)
    try:
        state = await connection.fetchrow("""
            SELECT current_database() AS database,
                   current_schema() AS schema,
                   to_regclass('public.alembic_version') IS NOT NULL AS has_version_table,
                   to_regclass('public.documents') IS NOT NULL AS has_documents
        """)
        print(f"Fresh database probe: {dict(state)}")
        if not state["has_version_table"] or not state["has_documents"]:
            raise AssertionError("Fresh schema is not visible through TEST_DATABASE_URL")
        revision = await connection.fetchval("SELECT version_num FROM alembic_version")
        has_vector = await connection.fetchval(
            "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector')"
        )
        print(f"Verified database {state['database']}: revision={revision}, vector={has_vector}")
        if revision != "20261223_0005" or not has_vector:
            raise AssertionError("Fresh database migrations are not visible to TEST_DATABASE_URL")
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(main())
