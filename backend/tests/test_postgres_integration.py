"""Database-backed regressions run by CI against PostgreSQL/pgvector."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.v1.data import SearchRequest, search


DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "TEST_DATABASE_URL is not configured")
class PostgreSQLIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine(DATABASE_URL)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_migrations_created_vector_and_cleanup_objects(self):
        async with self.engine.connect() as connection:
            extension = await connection.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector')"))
            cleanup_table = await connection.scalar(text("SELECT to_regclass('public.storage_cleanup_outbox') IS NOT NULL"))
            index = await connection.scalar(text("SELECT to_regclass('public.uq_notice_actions_identity') IS NOT NULL"))
        self.assertTrue(extension)
        self.assertTrue(cleanup_table)
        self.assertTrue(index)

    async def test_notice_action_identity_is_unique_after_dedup_migration(self):
        document_id, notice_id, action_id = uuid4(), uuid4(), uuid4()
        async with self.engine.connect() as connection:
            async with connection.begin():
                await connection.execute(text("""
                  INSERT INTO documents(id,filename,sha256_hash,doc_type,status,content_type,file_size_bytes,storage_key)
                  VALUES(:id,'dedup-test.txt',:hash,'notice','text_extracted','text/plain',1,:key)
                """), {"id": document_id, "hash": uuid4().hex * 2, "key": uuid4().hex * 2})
                await connection.execute(text("INSERT INTO notices(id,document_id,title) VALUES(:id,:doc,'dedup test')"),
                                         {"id": notice_id, "doc": document_id})
                await connection.execute(text("INSERT INTO notice_actions(id,notice_id,action_description) VALUES(:id,:notice,'Submit form')"),
                                         {"id": action_id, "notice": notice_id})
                with self.assertRaises(IntegrityError):
                    async with connection.begin_nested():
                        await connection.execute(text("INSERT INTO notice_actions(id,notice_id,action_description) VALUES(:id,:notice,' submit   FORM ')"),
                                                 {"id": uuid4(), "notice": notice_id})

    async def test_search_enforces_document_role_and_department_scope_in_sql(self):
        user_id = uuid4()
        user_department_document = uuid4()
        outside_department_document = uuid4()
        async with self.engine.connect() as connection:
            async with connection.begin():
                await connection.execute(text("""
                  INSERT INTO users(id,email,hashed_password,role,department_code,is_active)
                  VALUES(:id,:email,'test-hash','student','CSE',true)
                """), {"id": user_id, "email": f"scope-{user_id}@example.test"})
                for document_id, filename, department, suffix in (
                    (user_department_document, "allowed.txt", "CSE", "a"),
                    (outside_department_document, "outside.txt", "EEE", "b"),
                ):
                    version_id = uuid4()
                    await connection.execute(text("""
                      INSERT INTO documents(id,filename,sha256_hash,doc_type,status,content_type,file_size_bytes,
                        storage_key,permitted_roles,permitted_departments)
                      VALUES(:id,:filename,:hash,'other','indexed','text/plain',1,:key,'[\"student\"]'::jsonb,
                        CAST(:departments AS jsonb))
                    """), {"id": document_id, "filename": filename, "hash": (suffix * 64),
                          "key": (("c" if suffix == "a" else "d") * 64), "departments": f'["{department}"]'})
                    await connection.execute(text("""
                      INSERT INTO document_versions(id,document_id,version_number,sha256_hash)
                      VALUES(:id,:doc,1,:hash)
                    """), {"id": version_id, "doc": document_id, "hash": (suffix * 64)})
                    await connection.execute(text("""
                      INSERT INTO chunks(id,document_id,version_id,ordinal,content)
                      VALUES(:id,:doc,:version,0,'quartzscope unique access evidence')
                    """), {"id": uuid4(), "doc": document_id, "version": version_id})
                session_factory = async_sessionmaker(bind=connection, expire_on_commit=False)
                async with session_factory() as session:
                    request = SimpleNamespace(state=SimpleNamespace(request_id=uuid4()))
                    with patch("app.api.v1.data.embed_texts", new=AsyncMock(return_value=None)):
                        result = await search(
                            SearchRequest(query="quartzscope", module="auto"), request,
                            {"id": user_id, "role": "student", "department_code": "CSE", "regulation_year": None},
                            session,
                        )
                self.assertEqual([item["document_name"] for item in result["results"]], ["allowed.txt"])

    async def test_storage_cleanup_outbox_retries_and_removes_successful_delete(self):
        from app.workers.recovery import cleanup_storage_once

        key = uuid4().hex * 2
        async with self.engine.begin() as connection:
            await connection.execute(text("INSERT INTO storage_cleanup_outbox(storage_key) VALUES(:key)"), {"key": key})

        storage = SimpleNamespace(delete_file=AsyncMock())
        with patch("app.workers.recovery.DocumentStorage", return_value=storage):
            self.assertEqual(await cleanup_storage_once(), 1)
        storage.delete_file.assert_awaited_once_with(key)
        async with self.engine.connect() as connection:
            remaining = await connection.scalar(
                text("SELECT count(*) FROM storage_cleanup_outbox WHERE storage_key=:key"), {"key": key}
            )
        self.assertEqual(remaining, 0)

        retry_key = uuid4().hex * 2
        async with self.engine.begin() as connection:
            await connection.execute(text("INSERT INTO storage_cleanup_outbox(storage_key) VALUES(:key)"), {"key": retry_key})
        storage.delete_file = AsyncMock(side_effect=OSError("temporary remote storage failure"))
        with patch("app.workers.recovery.DocumentStorage", return_value=storage):
            self.assertEqual(await cleanup_storage_once(), 0)
        async with self.engine.connect() as connection:
            attempts = await connection.scalar(
                text("SELECT attempts FROM storage_cleanup_outbox WHERE storage_key=:key"), {"key": retry_key}
            )
        self.assertEqual(attempts, 1)

    async def test_transient_ingestion_retry_resets_state_and_schedules_outbox(self):
        from app.workers.ingestion import _schedule_ingestion_retry

        document_id, version_id, job_id = uuid4(), uuid4(), uuid4()
        key = uuid4().hex * 2
        async with self.engine.begin() as connection:
            await connection.execute(text("""
              INSERT INTO documents(id,filename,sha256_hash,doc_type,status,content_type,file_size_bytes,storage_key)
              VALUES(:id,'retry.txt',:hash,'other','processing','text/plain',1,:key)
            """), {"id": document_id, "hash": key, "key": key})
            await connection.execute(text("""
              INSERT INTO document_versions(id,document_id,version_number,sha256_hash)
              VALUES(:version,:document,1,:hash)
            """), {"version": version_id, "document": document_id, "hash": key})
            await connection.execute(text("""
              INSERT INTO processing_jobs(id,document_id,version_id,status,stage,attempts,started_at)
              VALUES(:job,:document,:version,'processing','extracting',1,now())
            """), {"job": job_id, "document": document_id, "version": version_id})
            await connection.execute(text("INSERT INTO ingestion_outbox(processing_job_id,dispatched_at) VALUES(:job,now())"),
                                     {"job": job_id})
        async with self.sessions() as session:
            delay = await _schedule_ingestion_retry(session, document_id, job_id, "temporary provider error", 1)
        self.assertEqual(delay, 2)
        async with self.engine.connect() as connection:
            state = (await connection.execute(text("""
              SELECT d.status,j.status AS job_status,j.stage,o.dispatched_at,o.available_at>now() AS delayed
              FROM documents d JOIN processing_jobs j ON j.document_id=d.id
              JOIN ingestion_outbox o ON o.processing_job_id=j.id WHERE j.id=:job
            """), {"job": job_id})).mappings().one()
        self.assertEqual(state["status"], "pending")
        self.assertEqual(state["job_status"], "pending")
        self.assertEqual(state["stage"], "retry_scheduled")
        self.assertIsNone(state["dispatched_at"])
        self.assertTrue(state["delayed"])


if __name__ == "__main__":
    unittest.main()
