"""Assert Alembic bootstrapped and preserved legacy rows in CI."""
import asyncio
import os
from uuid import UUID

import asyncpg


async def main() -> None:
    connection = await asyncpg.connect(os.environ["TEST_LEGACY_DATABASE_URL"])
    try:
        revision = await connection.fetchval("SELECT version_num FROM alembic_version")
        action_count = await connection.fetchval(
            "SELECT count(*) FROM notice_actions WHERE notice_id=$1",
            UUID("c177a555-1e46-4b5d-9de8-4a8212af0002"),
        )
        event_count = await connection.fetchval(
            "SELECT count(*) FROM calendar_events WHERE notice_id=$1",
            UUID("c177a555-1e46-4b5d-9de8-4a8212af0002"),
        )
        linked_events = await connection.fetchval(
            "SELECT count(*) FROM calendar_events WHERE notice_id=$1 AND notice_action_id IS NOT NULL",
            UUID("c177a555-1e46-4b5d-9de8-4a8212af0002"),
        )
        if revision != "20261223_0005" or action_count != 1 or event_count != 2 or linked_events != 1:
            raise AssertionError("Legacy migration did not preserve and deduplicate expected rows")
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(main())
