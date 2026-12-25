"""Background vectors: priority, completion, and behaviour at the provider's rate limit."""
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from redis.asyncio import Redis

from app.core.config import get_settings
from app.services.embedding_budget import take
from app.workers import embedding
from workflow_support import WorkflowTestCase


def rate_limited(body: str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://provider.test")
    return httpx.HTTPStatusError("limited", request=request, response=httpx.Response(429, request=request, text=body))


class PauseTests(unittest.TestCase):
    def test_pause_follows_the_limit_that_was_hit(self):
        self.assertEqual(embedding.pause_after(rate_limited("Quota EmbedContentRequestsPerDay exceeded")), 3600)
        self.assertEqual(embedding.pause_after(rate_limited("Please retry in 93.4s")), 98)
        self.assertEqual(embedding.pause_after(rate_limited("Please retry in 3s")), 60)
        self.assertEqual(embedding.pause_after(httpx.ConnectError("down")), 300)


class BackgroundEmbeddingTests(WorkflowTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.execute("UPDATE documents SET status='discarded'")
        settings = get_settings()
        for name, value in (("ai_provider", "gemini"), ("gemini_api_key", "test-key")):
            item = patch.object(settings, name, value)
            item.start()
            self.addCleanup(item.stop)

    async def status(self, document):
        return await self.scalar("SELECT status FROM documents WHERE id=CAST(:id AS uuid)", id=document)

    async def test_rate_limit_keeps_the_text_and_the_loop_finishes_it(self):
        with patch("app.workers.ingestion.embed_texts", new=AsyncMock(side_effect=rate_limited("retry in 3s"))) as provider:
            campus, _ = await self.upload(self.platform, "wifi.txt", "campus", "Wireless access. " * 300, title="Campus wifi")
            course, _ = await self.upload(self.platform, "course.txt", "curriculum", "SEMESTER I\n19CSE101 Programming 3 0 2 4",
                                          department_code=self.dept, regulation_year="2019")
        self.assertEqual(provider.await_count, 2)  # No immediate retries against an exhausted quota.
        self.assertEqual([await self.status(campus), await self.status(course)], ["text_extracted"] * 2)
        passages = await self.scalar("SELECT count(*) FROM chunks WHERE document_id=CAST(:id AS uuid)", id=campus)
        self.assertGreater(passages, 1)
        self.assertEqual(passages, await self.scalar(
            "SELECT count(*) FROM chunks WHERE document_id=CAST(:id AS uuid) AND content LIKE 'Campus wifi%'", id=campus))

        embed = AsyncMock(side_effect=lambda texts: [[0.1] * 1536 for _ in texts])
        with patch.object(embedding, "embed_texts", new=embed):
            self.assertEqual(await embedding.embed_pending(1), 1)
            self.assertEqual(await self.status(campus), "text_extracted")
            self.assertEqual(await embedding.embed_pending(passages - 1), passages - 1)
            self.assertEqual([await self.status(campus), await self.status(course)], ["indexed", "text_extracted"])
            while await embedding.embed_pending():
                pass
        self.assertEqual(await self.status(course), "indexed")

    async def test_indexing_stops_at_the_daily_budget(self):
        course, _ = await self.upload(self.platform, "notes.txt", "campus", "Library hours. " * 400)
        embed = AsyncMock(side_effect=lambda texts: [[0.1] * 1536 for _ in texts])
        with patch.object(get_settings(), "embeddings_per_day", 1), patch.object(embedding, "embed_texts", new=embed), \
                patch.object(embedding, "take", new=AsyncMock(return_value=False)):
            self.assertEqual(await embedding.embed_pending(5), 0)
        embed.assert_not_awaited()
        self.assertEqual(await self.status(course), "text_extracted")

    @unittest.skipUnless(os.getenv("TEST_REDIS_URL"), "TEST_REDIS_URL is not configured")
    async def test_budget_counts_what_was_taken(self):
        settings = get_settings()
        with patch.object(settings, "redis_url", os.getenv("TEST_REDIS_URL")):
            connection = Redis.from_url(settings.redis_url)
            await connection.delete(*(await connection.keys("campus-os:embeddings:*")) or ["none"])
            with patch.object(settings, "embeddings_per_day", 10):
                self.assertEqual([await take(6), await take(6), await take(4), await take(1)], [True, False, True, False])
            with patch.object(settings, "embeddings_per_day", 0):
                self.assertTrue(await take(1000))
            await connection.aclose()

    async def test_nothing_is_sent_without_a_provider(self):
        with patch.object(get_settings(), "ai_provider", "none"), patch.object(embedding, "embed_texts", new=AsyncMock()) as embed:
            self.assertEqual(await embedding.embed_pending(), 0)
        embed.assert_not_awaited()
