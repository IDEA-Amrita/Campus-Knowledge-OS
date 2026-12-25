"""Provider contracts, checked with a fake HTTP transport. No network calls."""
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from app.core.config import Settings
from app.services import ai

_CLIENT = httpx.AsyncClient
KEY = "test-gemini-key"


def settings(**overrides) -> Settings:
    return Settings(_env_file=None, **{"jwt_secret_key": "x" * 40, "gemini_api_key": KEY, "openai_api_key": "", **overrides})


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def use(self, handler, config=None):
        for item in (patch("app.services.ai.httpx.AsyncClient", lambda **kw: _CLIENT(transport=httpx.MockTransport(handler), **kw)),
                     patch("app.services.ai.get_settings", return_value=config or settings())):
            item.start()
            self.addCleanup(item.stop)

    async def test_gemini_embeddings_use_matching_model_dimensions_and_task_prefix(self):
        seen = []

        def handler(request):
            seen.append((request, json.loads(request.content)))
            return httpx.Response(200, json={"embeddings": [{"values": [0.1] * 1536}]})

        self.use(handler)
        await ai.embed_texts(["paging"], "document")
        await ai.embed_texts(["paging"], "query")
        texts = [body["requests"][0]["content"]["parts"][0]["text"] for _, body in seen]
        self.assertEqual(texts, ["title: none | text: paging", "task: search result | query: paging"])
        for request, body in seen:
            self.assertEqual(request.headers["x-goog-api-key"], KEY)
            self.assertNotIn(KEY, str(request.url))
            self.assertEqual(body["requests"][0]["outputDimensionality"], 1536)
            self.assertNotIn("taskType", body["requests"][0])

    async def test_wrong_dimensions_or_count_are_rejected(self):
        for vectors in ([[0.1] * 768], [[0.1] * 1536] * 2, [[float("inf")] * 1536]):
            payload = json.dumps({"embeddings": [{"values": vector} for vector in vectors]})
            self.use(lambda request: httpx.Response(200, content=payload))
            with self.assertRaises(ValueError):
                await ai.embed_texts(["one"])

    async def test_fabricated_citation_is_rejected(self):
        evidence = [{"chunk_id": uuid4(), "document_name": "a.pdf", "page_number": 1, "section": None, "content": "text"}]

        def reply(citation):
            answer = {"answer": "x", "abstained": False, "abstention_reason": None, "citation_chunk_ids": [citation], "confidence": "high"}
            return httpx.Response(200, json={"steps": [{"type": "thought"}, {"type": "model_output", "content": [
                {"type": "text", "text": json.dumps(answer)}]}]})

        self.use(lambda request: reply(str(evidence[0]["chunk_id"])))
        self.assertEqual((await ai.answer_from_evidence("q", evidence))["answer"], "x")
        self.use(lambda request: reply(str(uuid4())))
        with self.assertRaises(ValueError):
            await ai.answer_from_evidence("q", evidence)

    async def test_a_temporary_failure_is_tried_once_more(self):
        evidence = [{"chunk_id": uuid4(), "document_name": "a.pdf", "page_number": 1, "section": None, "content": "text"}]
        answer = {"answer": "x", "abstained": False, "abstention_reason": None, "citation_chunk_ids": [str(evidence[0]["chunk_id"])], "confidence": "high"}
        good = httpx.Response(200, json={"steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps(answer)}]}]})
        for first, calls in ((httpx.Response(503), 2), (httpx.Response(429), 1)):
            replies, seen = iter([first, good]), []
            self.use(lambda request: seen.append(request) or next(replies))
            with self.subTest(first.status_code), self.assertLogs("campus_os.ai", "WARNING"):
                if calls == 2:
                    self.assertEqual((await ai.answer_from_evidence("q", evidence))["answer"], "x")
                else:
                    with self.assertRaises(httpx.HTTPStatusError):
                        await ai.answer_from_evidence("q", evidence)
            self.assertEqual(len(seen), calls)

    async def test_no_key_means_no_provider(self):
        self.use(lambda request: self.fail("no request expected"), settings(gemini_api_key=""))
        self.assertIsNone(await ai.embed_texts(["one"]))

    def test_provider_selection(self):
        self.assertEqual(settings().active_ai_provider, "gemini")
        self.assertEqual(settings(openai_api_key="k").active_embedding_model, "gemini-embedding-2")
        self.assertEqual(settings(gemini_api_key="", openai_api_key="k").active_ai_provider, "openai")
        self.assertEqual(settings(ai_provider="openai").active_ai_provider, "none")


if __name__ == "__main__":
    unittest.main()
