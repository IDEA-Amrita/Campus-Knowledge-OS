"""Redis-backed tests for idempotent worker recovery dispatch."""
import os
import unittest
from uuid import uuid4

from redis import Redis
from rq import Queue
from rq.job import Job

from app.workers.recovery import QUEUE_NAME, _enqueue


REDIS_URL = os.getenv("TEST_REDIS_URL")


@unittest.skipUnless(REDIS_URL, "TEST_REDIS_URL is not configured")
class RedisRecoveryIntegrationTests(unittest.TestCase):
    def test_dispatch_is_idempotent_when_outbox_commit_was_lost(self):
        connection = Redis.from_url(REDIS_URL)
        processing_job_id = uuid4()
        document_id = uuid4()
        rq_job_id = f"ingestion-{processing_job_id}"
        queue = Queue(QUEUE_NAME, connection=connection)
        try:
            connection.ping()
            _enqueue(connection, document_id, processing_job_id)
            first = Job.fetch(rq_job_id, connection=connection)
            _enqueue(connection, document_id, processing_job_id)
            second = Job.fetch(rq_job_id, connection=connection)
            self.assertEqual(first.id, second.id)
            self.assertEqual(connection.lrange(queue.key, 0, -1).count(rq_job_id.encode()), 1)
            self.assertEqual(second.args, (str(document_id), str(processing_job_id)))
        finally:
            queue.remove(rq_job_id)
            try:
                Job.fetch(rq_job_id, connection=connection).delete()
            except Exception:
                pass
            connection.close()


if __name__ == "__main__":
    unittest.main()
