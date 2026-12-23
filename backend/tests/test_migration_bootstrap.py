import unittest

from app.core.migration_bootstrap import LEGACY_BASE_TABLES, is_legacy_baseline, sqlalchemy_config_url


class MigrationBootstrapTests(unittest.TestCase):
    def test_stamps_only_a_complete_unversioned_legacy_schema(self):
        self.assertTrue(is_legacy_baseline(set(LEGACY_BASE_TABLES)))
        self.assertFalse(is_legacy_baseline(set(LEGACY_BASE_TABLES) - {"documents"}))
        self.assertFalse(is_legacy_baseline(set(LEGACY_BASE_TABLES) | {"alembic_version"}))
        self.assertFalse(is_legacy_baseline(set()))

    def test_alembic_config_escapes_percent_encoded_credentials(self):
        self.assertEqual(
            sqlalchemy_config_url("postgresql+asyncpg://user:p%40ss@host/db"),
            "postgresql+asyncpg://user:p%%40ss@host/db",
        )


if __name__ == "__main__":
    unittest.main()
