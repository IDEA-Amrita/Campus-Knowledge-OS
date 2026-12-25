"""Accounts, document lifecycle, source access, and recovery over HTTP."""
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pymupdf

from app.workers.recovery import dispatch_once
from workflow_support import PASSWORD, WorkflowTestCase


def pdf_bytes(*pages):
    with pymupdf.open() as pdf:
        for content in pages:
            pdf.new_page().insert_text((72, 72), f"{content}\n{uuid4().hex}")
        return pdf.tobytes()


class PlatformWorkflowTests(WorkflowTestCase):
    async def test_login_throttle_blocks_even_the_right_password(self):
        email = f"{uuid4().hex}@example.com"
        await self.call("POST", "/admin/users", self.platform, 201,
                        json={"email": email, "password": PASSWORD, "role": "student", "department_code": self.dept})
        for _ in range(8):
            await self.call("POST", "/auth/login", {}, 401, json={"email": email, "password": "wrong"})
        await self.call("POST", "/auth/login", {}, 429, json={"email": email, "password": PASSWORD})

    async def test_password_change_revokes_other_sessions(self):
        email = f"{uuid4().hex}@example.com"
        await self.call("POST", "/admin/users", self.platform, 201,
                        json={"email": email, "password": PASSWORD, "role": "student", "department_code": self.dept})
        first, second = [{"Authorization": "Bearer " + (await self.call("POST", "/auth/login", {}, json={
            "email": email, "password": PASSWORD}))["access_token"]} for _ in range(2)]
        await self.call("POST", "/auth/password", first, 403, json={"current_password": "no", "new_password": "another-password-1"})
        await self.call("POST", "/auth/password", first, json={"current_password": PASSWORD, "new_password": "another-password-1"})
        await self.call("GET", "/auth/me", first)
        await self.call("GET", "/auth/me", second, 401)

    async def test_admin_routes_reject_students_and_scope_department_admins(self):
        for path in ("/admin/documents", "/admin/users", "/admin/notices", "/admin/audit-log"):
            await self.call("GET", path, self.student, 403)
            await self.call("GET", path, {}, 401)
        await self.call("GET", "/admin/audit-log", self.dept_admin, 403)
        users = await self.call("GET", "/admin/users?limit=100", self.dept_admin)
        self.assertEqual({item["department_code"] for item in users["items"]}, {self.dept})
        self.assertNotIn("hashed_password", users["items"][0])

    async def test_source_file_and_page_follow_document_permissions(self):
        document, result = await self.upload(self.dept_admin, "../../evil name.pdf", "other", pdf_bytes("First page", "Second page"))
        self.assertEqual(result["status"], "text_extracted")
        page = await self.call("GET", f"/documents/{document}/pages/2", self.student)
        self.assertEqual((page.headers["content-type"], page.headers["x-page-count"]), ("image/png", "2"))
        await self.call("GET", f"/documents/{document}/pages/3", self.student, 404)
        original = await self.call("GET", f"/documents/{document}/file", self.student)
        self.assertTrue(original.content.startswith(b"%PDF-"))
        self.assertNotIn("..", original.headers["content-disposition"])
        for path in ("file", "pages/1"):
            await self.call("GET", f"/documents/{document}/{path}", self.outsider, 404)
            await self.call("GET", f"/documents/{document}/{path}", {}, 404)

    async def test_upload_rejects_bad_content_metadata_and_duplicates(self):
        async def attempt(name, body, metadata, expected):
            await self.call("POST", "/admin/documents", self.platform, expected, files={"file": (name, body)},
                            data={"doc_type": "pyq", "metadata": metadata})
        await attempt("a.pdf", b"not a pdf", "{}", 415)
        await attempt("a.exe", b"MZ", "{}", 415)
        await attempt("a.txt", b"", "{}", 400)
        await attempt("a.txt", b"x", '{"academic_year":"soon"}', 400)
        await attempt("a.txt", b"x", '{"exam_type":"party"}', 400)
        body = uuid4().hex.encode()
        await attempt("a.txt", body, "{}", 202)
        await attempt("b.txt", body, "{}", 409)
        await self.call("POST", "/admin/documents", self.dept_admin, 403, files={"file": ("c.txt", uuid4().hex.encode())},
                        data={"doc_type": "other", "metadata": f'{{"department_code":"{self.other}"}}'})

    async def test_damaged_pdf_fails_with_a_readable_reason(self):
        document, result = await self.upload(self.platform, "bad.pdf", "other", b"%PDF-1.4 " + uuid4().hex.encode())
        self.assertEqual(result["status"], "failed")
        detail = await self.call("GET", f"/admin/documents/{document}", self.platform)
        self.assertIn("could not be opened", detail["error_message"])

    async def test_provider_outage_retries_then_keeps_searchable_text(self):
        outage = AsyncMock(side_effect=httpx.ConnectError("provider down"))
        with patch("app.workers.ingestion.embed_texts", new=outage):
            document, result = await self.upload(self.platform, "o.txt", "other", "quasar timetable")
            states = [result["status"]]
            for _ in range(2):
                states.append((await self.process(document))["status"])
        self.assertEqual(states, ["retrying", "retrying", "text_extracted"])
        # Recovery completes the index without duplicating passages.
        vectors = AsyncMock(side_effect=lambda texts: [[0.5] * 1536 for _ in texts])
        await self.call("POST", f"/admin/documents/{document}/retry", self.platform, 202)
        with patch("app.workers.ingestion.embed_texts", new=vectors):
            self.assertEqual((await self.process(document))["status"], "indexed")
        self.assertEqual(await self.scalar("SELECT count(*) FROM chunks WHERE document_id=:d", d=document), 1)
        await self.call("POST", f"/admin/documents/{document}/retry", self.platform, 409)
        await self.call("POST", f"/admin/documents/{document}/retry?force=true", self.platform, 202)

    async def test_old_exhausted_job_does_not_fail_a_recovered_document(self):
        document, _ = await self.upload(self.platform, "r.txt", "other", "recovered")
        await self.execute("""INSERT INTO processing_jobs(id,document_id,version_id,status,error_code)
            SELECT :id,document_id,id,'failed','RETRY_EXHAUSTED' FROM document_versions WHERE document_id=:d""", id=uuid4(), d=document)
        await dispatch_once()
        self.assertEqual(await self.scalar("SELECT status FROM documents WHERE id=:d", d=document), "text_extracted")

    async def test_vectors_from_another_model_are_ignored(self):
        with patch("app.workers.ingestion.embed_texts", new=AsyncMock(side_effect=lambda texts: [[0.5] * 1536 for _ in texts])):
            document, _ = await self.upload(self.dept_admin, "v.txt", "other", "zirconium lattice")
        with patch("app.api.v1.data.embed_texts", new=AsyncMock(return_value=[[0.5] * 1536])):
            async def found():
                result = await self.call("POST", "/search", self.student, json={"query": "unrelated words"})
                return [item["document_id"] for item in result["results"]]
            self.assertEqual(await found(), [document])
            await self.execute("UPDATE chunks SET embedding_model='older-model' WHERE document_id=:d", d=document)
            self.assertEqual(await found(), [])

    async def test_search_falls_back_when_the_provider_fails(self):
        await self.upload(self.dept_admin, "f.txt", "other", "The library opens at eight in the morning")
        with patch("app.api.v1.data.embed_texts", new=AsyncMock(side_effect=httpx.ConnectError("down"))):
            result = await self.call("POST", "/search", self.student, json={"query": "when does the library open"})
        self.assertTrue(result["degraded"])
        self.assertEqual(len(result["results"]), 1)

    async def test_campus_information_with_validity_dates(self):
        key = uuid4().hex
        body = {"category": "facilities", "title": "Pool", "visibility": {"public": True}, "valid_from": "2020-01-01"}
        await self.call("PUT", f"/admin/campus/info/{key}", self.platform, json=body)
        self.assertEqual((await self.call("GET", f"/campus/info/{key}", {}))["title"], "Pool")
        await self.call("PUT", f"/admin/campus/info/{key}", self.platform, 422, json={**body, "valid_until": "2019-01-01"})


if __name__ == "__main__":
    unittest.main()
