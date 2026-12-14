"""Unit checks for ingestion states and unverified notice candidates."""
import unittest

from app.workers.ingestion import _has_complete_embeddings, _notice_candidates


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


if __name__ == "__main__":
    unittest.main()
