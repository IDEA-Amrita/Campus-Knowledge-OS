"""Create Campus Knowledge OS initial schema."""
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision="20261209_0001"
down_revision=None
branch_labels=None
depends_on=None


def upgrade():
    sql_path=Path(__file__).resolve().parents[2]/"migrations"/"001_initial.sql"
    has_application_role = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='campusos_app')")
    )
    for statement in sql_path.read_text(encoding="utf-8").split(";"):
        statement=statement.strip()
        # Role creation is environment-specific. Local Docker provisions this
        # role before the SQL init script; managed databases and CI may not.
        # Do not fail the schema migration solely because that optional role
        # has not been provisioned yet.
        if statement and (has_application_role or not statement.upper().startswith(("GRANT ", "REVOKE "))):
            op.execute(statement)


def downgrade():
    for table in ("audit_log","calendar_events","campus_information","timetable_entries","pyq_questions",
                  "pyq_papers","notice_actions","notices","course_prerequisites","curriculum_courses",
                  "chunks","ingestion_outbox","processing_jobs","document_versions","documents","auth_sessions","users"):
        op.drop_table(table)
