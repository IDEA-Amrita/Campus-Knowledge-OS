"""Shared setup for tests that drive the API over HTTP with a real database."""
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.auth import _b64
from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.main import app
from app.workers.ingestion import _process

PASSWORD = "workflow-password-1"
# The stored round count is honoured on verification, so fixtures can use a cheap hash.
_HASH = "pbkdf2_sha256$1000$" + _b64(b"0" * 16) + "$" + _b64(hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), b"0" * 16, 1000))


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL is not configured")
class WorkflowTestCase(unittest.IsolatedAsyncioTestCase):
    """Each test uses its own random departments, so tests can share a database."""

    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        for item in (patch.object(get_settings(), "storage_dir", folder.name),
                     patch("app.api.v1.data.embed_texts", new=AsyncMock(return_value=None)),
                     patch("app.workers.ingestion.embed_texts", new=AsyncMock(return_value=None)),
                     patch("app.api.v1.data.answer_from_evidence", new=AsyncMock(return_value=None))):
            item.start()
            self.addCleanup(item.stop)
        self.dept, self.other = f"A{uuid4().hex[:6]}".upper(), f"B{uuid4().hex[:6]}".upper()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test/api/v1")
        self.platform = await self.user("platform_admin", None)
        self.dept_admin = await self.user("department_admin", self.dept)
        self.student = await self.user("student", self.dept, "2019")
        self.outsider = await self.user("student", self.other, "2019")

    async def asyncTearDown(self):
        await self.client.aclose()
        await engine.dispose()

    async def user(self, role, department, regulation=None):
        email = f"{role}-{uuid4().hex}@example.com"
        async with SessionLocal() as session:
            await session.execute(text("""INSERT INTO users(id,email,hashed_password,role,department_code,regulation_year,is_active)
                VALUES(:id,:email,:password,:role,:department,:regulation,true)"""),
                {"id": uuid4(), "email": email, "password": _HASH, "role": role, "department": department, "regulation": regulation})
            await session.commit()
        response = await self.client.post("/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    async def call(self, method, path, user, expected=200, **kwargs):
        response = await self.client.request(method, path, headers=user, **kwargs)
        self.assertEqual(response.status_code, expected, f"{method} {path}: {response.text[:400]}")
        return response.json() if "json" in response.headers.get("content-type", "") else response

    async def upload(self, user, name, kind, content, **metadata):
        body = content if isinstance(content, bytes) else f"{content}\nRef {uuid4().hex}\n".encode()
        accepted = await self.call("POST", "/admin/documents", user, 202, files={"file": (name, body)},
                                   data={"doc_type": kind, "metadata": json.dumps(metadata)})
        return accepted["document_id"], await self.process(accepted["document_id"])

    async def process(self, document_id):
        return await _process(UUID(document_id))

    async def scalar(self, sql, **params):
        async with SessionLocal() as session:
            return await session.scalar(text(sql), params)

    async def execute(self, sql, **params):
        async with SessionLocal() as session:
            await session.execute(text(sql), params)
            await session.commit()

    async def execute_as_owner(self, sql, **params):
        """For clean-up that the application's own role is not allowed to do."""
        owner = create_async_engine(os.environ["TEST_DATABASE_URL"])
        async with owner.begin() as connection:
            await connection.execute(text(sql), params)
        await owner.dispose()
