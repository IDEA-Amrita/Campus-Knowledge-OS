"""Create Campus Knowledge OS initial schema."""
from pathlib import Path

from alembic import op

revision="20261209_0001"
down_revision=None
branch_labels=None
depends_on=None


def upgrade():
    sql_path=Path(__file__).resolve().parents[2]/"migrations"/"001_initial.sql"
    for statement in sql_path.read_text(encoding="utf-8").split(";"):
        statement=statement.strip()
        if statement:
            op.execute(statement)


def downgrade():
    for table in ("audit_log","calendar_events","campus_information","timetable_entries","pyq_questions",
                  "pyq_papers","notice_actions","notices","course_prerequisites","curriculum_courses",
                  "chunks","ingestion_outbox","processing_jobs","document_versions","documents","auth_sessions","users"):
        op.drop_table(table)
