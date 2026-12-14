"""Regression checks for role scopes and citation provenance."""
import unittest
from uuid import uuid4

from app.api.v1.data import (
    _authorized_citations,
    _curriculum_chunk_filters,
    _notice_visibility_clause,
    _scope,
)


class RetrievalScopeTests(unittest.TestCase):
    def test_notice_audience_rules_cover_roles_departments_and_regulations(self):
        clause = _notice_visibility_clause()
        for expected in ("n.is_active", "n.expiry_date", "n.audience_scope->'roles'",
                         "n.audience_scope->'departments'", "n.audience_scope->'years'",
                         ":role", ":department", ":regulation_year"):
            self.assertIn(expected, clause)

    def test_scope_parameters_and_student_regulation_filters(self):
        roles = [
            {"role": "student", "department_code": "CSE", "regulation_year": "2021"},
            {"role": "faculty", "department_code": "EEE", "regulation_year": "2022"},
            {"role": "department_admin", "department_code": "CSE", "regulation_year": None},
            {"role": "platform_admin", "department_code": None, "regulation_year": None},
        ]
        for user in roles:
            with self.subTest(role=user["role"]):
                _, params = _scope(user)
                self.assertEqual(params, {"role": user["role"], "department": user["department_code"] or ""})

        user = {"role": "student", "department_code": "CSE", "regulation_year": "2021"}
        clauses, params = _curriculum_chunk_filters(
            user, {"department_code": "EEE", "regulation_year": "2022", "semester": 4})
        sql = " ".join(clauses)
        self.assertIn("c.metadata->>'department_code'=:scope_department", sql)
        self.assertIn("c.metadata->>'regulation_year'=:scope_regulation", sql)
        self.assertEqual(params, {
            "scope_department": "CSE", "scope_regulation": "2021",
            "filter_department_code": "EEE", "filter_regulation_year": "2022",
            "filter_semester": "4",
        })

    def test_citations_cannot_reference_chunks_outside_retrieved_sources(self):
        chunk_id, document_id = uuid4(), uuid4()
        source = {"chunk_id": chunk_id, "document_id": document_id, "document_name": "source.pdf"}
        citations = _authorized_citations([source], [str(chunk_id), str(uuid4())])
        self.assertEqual(citations, [source])


if __name__ == "__main__":
    unittest.main()
