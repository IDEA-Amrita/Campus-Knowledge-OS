"""Pure helpers used to safely bootstrap Alembic over the SQL legacy schema."""

BASELINE_REVISION = "20261209_0001"
LEGACY_BASE_TABLES = frozenset({
    "users", "auth_sessions", "documents", "document_versions", "processing_jobs", "chunks",
    "curriculum_courses", "course_prerequisites", "notices", "notice_actions", "pyq_papers",
    "pyq_questions", "timetable_entries", "calendar_events", "campus_information", "audit_log",
})


def is_legacy_baseline(tables: set[str]) -> bool:
    """Recognize only the complete SQL-created baseline, excluding outbox migrations."""
    return "alembic_version" not in tables and LEGACY_BASE_TABLES.issubset(tables)


def sqlalchemy_config_url(url: str) -> str:
    """Escape percent-encoded credentials for Alembic's ConfigParser setting."""
    return url.replace("%", "%%")
