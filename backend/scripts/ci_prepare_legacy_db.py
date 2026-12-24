"""Create an SQL-bootstrapped legacy schema with duplicate notice data for CI."""
import asyncio
import os
from pathlib import Path
from uuid import UUID

import asyncpg


async def main() -> None:
    admin_url = os.environ["CI_ADMIN_DATABASE_URL"]
    admin = await asyncpg.connect(admin_url)
    try:
        role = await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname='campusos_app'")
        if not role:
            await admin.execute("CREATE ROLE campusos_app")
        for database in ("campusos_fresh", "campusos_legacy"):
            exists = await admin.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", database)
            if not exists:
                await admin.execute(f'CREATE DATABASE "{database}"')
    finally:
        await admin.close()

    legacy_url = admin_url.rsplit("/", 1)[0] + "/campusos_legacy"
    legacy = await asyncpg.connect(legacy_url)
    try:
        sql = (Path(__file__).resolve().parents[1] / "migrations" / "001_initial.sql").read_text(encoding="utf-8")
        for statement in sql.split(";"):
            if statement.strip():
                await legacy.execute(statement)
        document_id = UUID("c177a555-1e46-4b5d-9de8-4a8212af0001")
        notice_id = UUID("c177a555-1e46-4b5d-9de8-4a8212af0002")
        first_action = UUID("c177a555-1e46-4b5d-9de8-4a8212af0003")
        duplicate_action = UUID("c177a555-1e46-4b5d-9de8-4a8212af0004")
        await legacy.execute("""
          INSERT INTO documents(id,filename,sha256_hash,doc_type,status,content_type,file_size_bytes,storage_key)
          VALUES($1,'legacy-notice.txt',$2,'notice','text_extracted','text/plain',1,$3)
        """, document_id, "e" * 64, "e" * 64)
        await legacy.execute("INSERT INTO notices(id,document_id,title) VALUES($1,$2,'legacy notice')", notice_id, document_id)
        await legacy.execute("""
          INSERT INTO notice_actions(id,notice_id,action_description) VALUES
          ($1,$3,'Submit the form'),($2,$3,' submit   THE FORM ')
        """, first_action, duplicate_action, notice_id)
        await legacy.execute("""
          INSERT INTO calendar_events(id,title,event_type,starts_at,notice_id,notice_action_id) VALUES
          ('c177a555-1e46-4b5d-9de8-4a8212af0005','first','deadline',now(),$1,$2),
          ('c177a555-1e46-4b5d-9de8-4a8212af0006','second','deadline',now(),$1,$3)
        """, notice_id, first_action, duplicate_action)
    finally:
        await legacy.close()


if __name__ == "__main__":
    asyncio.run(main())
