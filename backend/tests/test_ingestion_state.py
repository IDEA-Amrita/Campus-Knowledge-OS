"""Unit checks for ingestion states and unverified notice candidates."""
import unittest
from unittest.mock import patch

from app.workers.ingestion import _embed_in_batches, _has_complete_embeddings, _notice_candidates


class IngestionStateTests(unittest.TestCase):
    def test_embedding_state_requires_a_vector_for_every_chunk(self):
        self.assertFalse(_has_complete_embeddings(None, 2))
        self.assertFalse(_has_complete_embeddings([[0.1]], 2))
        self.assertFalse(_has_complete_embeddings([], 0))
        self.assertTrue(_has_complete_embeddings([[0.1], [0.2]], 2))

    def test_notice_extractions_are_candidates_not_assigned_dates(self):
        candidates = _notice_candidates([
            "Issued on 2026-12-01",
            "Please submit the form by 15/12/2026.",
        ])
        self.assertEqual(candidates["dates"], ["2026-12-01", "2026-12-15"])
        self.assertFalse(candidates["verified"])
        self.assertEqual(len(candidates["action_candidates"]), 1)
        self.assertNotIn("issue_date", candidates)
        self.assertNotIn("effective_date", candidates)

    def test_pyq_embedding_batches_cover_every_question_and_preserve_order(self):
        async def run():
            lengths = []

            async def embed(batch):
                lengths.append(len(batch))
                return [[float(index)] for index, _ in enumerate(batch)]

            with patch("app.workers.ingestion.embed_texts", new=embed):
                result = await _embed_in_batches([f"q{index}" for index in range(205)])
            self.assertEqual(lengths, [100, 100, 5])
            self.assertEqual(len(result), 205)
            self.assertEqual(result[-1], [4.0])

        import asyncio
        asyncio.run(run())

    def test_partial_embedding_batch_is_not_reported_complete(self):
        async def run():
            async def embed(batch):
                return [[0.1]] if batch == ["a"] else None

            with patch("app.workers.ingestion.embed_texts", new=embed):
                result = await _embed_in_batches(["a", "b"], batch_size=1)
            self.assertIsNone(result)

        import asyncio
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
