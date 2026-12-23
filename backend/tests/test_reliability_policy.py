import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.api.v1.documents import _cleanup_new_file
from app.services.ai import _validate_answer_result, _validate_citation_ids
from app.services.document_storage import DocumentStorage
from app.workers.retry_policy import MAX_PROCESSING_ATTEMPTS, is_retryable_error, retry_delay


class ReliabilityPolicyTests(unittest.TestCase):
    def test_retry_policy_uses_capped_exponential_backoff(self):
        self.assertEqual(MAX_PROCESSING_ATTEMPTS, 3)
        self.assertEqual([retry_delay(attempt) for attempt in (1, 2, 3, 20)], [2, 4, 8, 300])
        self.assertTrue(is_retryable_error(TimeoutError("temporary")))
        self.assertFalse(is_retryable_error(ValueError("invalid PDF")))

    def test_retry_policy_retries_rate_limits_and_server_errors_only(self):
        transient = httpx.HTTPStatusError(
            "rate limited", request=httpx.Request("POST", "https://example.invalid"),
            response=httpx.Response(429),
        )
        permanent = httpx.HTTPStatusError(
            "bad request", request=httpx.Request("POST", "https://example.invalid"),
            response=httpx.Response(400),
        )
        self.assertTrue(is_retryable_error(transient))
        self.assertFalse(is_retryable_error(permanent))

    def test_citations_reject_unknown_and_duplicate_source_ids(self):
        source_id = uuid4()
        evidence = [{"chunk_id": source_id}]
        self.assertEqual(_validate_citation_ids([str(source_id)], evidence), [str(source_id)])
        with self.assertRaises(ValueError):
            _validate_citation_ids([str(uuid4())], evidence)
        with self.assertRaises(ValueError):
            _validate_citation_ids([str(source_id), str(source_id)], evidence)

    def test_answer_schema_rejects_unhashable_confidence_without_runtime_error(self):
        evidence = [{"chunk_id": uuid4()}]
        with self.assertRaises(ValueError):
            _validate_answer_result({"confidence": []}, evidence)


class StorageCleanupTests(unittest.IsolatedAsyncioTestCase):
    def test_supabase_delete_treats_already_missing_object_as_cleaned(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        storage = object.__new__(DocumentStorage)
        storage.settings = SimpleNamespace(
            supabase_service_role_key="test-only", supabase_url="https://storage.invalid",
            supabase_storage_bucket="campus-documents",
        )
        response = SimpleNamespace(status_code=404, raise_for_status=MagicMock())
        client = MagicMock()
        client.__enter__.return_value = client
        client.__exit__.return_value = None
        client.delete.return_value = response
        with patch("app.services.document_storage.httpx.Client", return_value=client):
            storage._delete_supabase("a" * 64)
        response.raise_for_status.assert_not_called()

    async def test_failed_immediate_delete_is_written_to_cleanup_outbox(self):
        class Storage:
            delete_file = AsyncMock(side_effect=OSError("temporarily unavailable"))

        class Session:
            execute = AsyncMock()
            scalar = AsyncMock(return_value=None)
            commit = AsyncMock()
            rollback = AsyncMock()

        key = "a" * 64
        session = Session()
        await _cleanup_new_file(session, Storage(), key, 123, True)
        self.assertEqual(Storage.delete_file.await_count, 1)
        self.assertEqual(session.rollback.await_count, 1)
        self.assertEqual(session.commit.await_count, 1)
        statements = [str(call.args[0]) for call in session.execute.await_args_list]
        self.assertTrue(any("storage_cleanup_outbox" in statement for statement in statements))

    async def test_uncreated_shared_object_is_not_deleted(self):
        class Storage:
            delete_file = AsyncMock()

        class Session:
            execute = AsyncMock()
            scalar = AsyncMock(return_value=None)
            commit = AsyncMock()

        storage = Storage()
        await _cleanup_new_file(Session(), storage, "b" * 64, 123, False)
        storage.delete_file.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
