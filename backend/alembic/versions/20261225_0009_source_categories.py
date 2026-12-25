"""Sort source items into categories, and let timetables be replaced by a newer file."""
from alembic import op
from sqlalchemy import text


revision = "20261225_0009"
down_revision = "20261225_0008"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE source_items ADD COLUMN category varchar(30) NOT NULL DEFAULT 'other'")
    op.execute("ALTER TABLE source_items ADD COLUMN details jsonb NOT NULL DEFAULT '{}'")
    op.execute("UPDATE source_items SET category=CASE doc_type WHEN 'notice' THEN 'circulars' WHEN 'curriculum' THEN 'curricula' ELSE 'other' END")
    op.execute("CREATE INDEX ix_source_items_category ON source_items(source_key, category, state)")
    op.execute("CREATE INDEX ix_timetable_document ON timetable_entries(document_id)")
    has_application_role = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='campusos_app')")
    )
    if has_application_role:
        op.execute("GRANT DELETE ON timetable_entries TO campusos_app")


def downgrade():
    has_application_role = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='campusos_app')")
    )
    if has_application_role:
        op.execute("REVOKE DELETE ON timetable_entries FROM campusos_app")
    op.execute("DROP INDEX ix_timetable_document")
    op.execute("DROP INDEX ix_source_items_category")
    op.execute("ALTER TABLE source_items DROP COLUMN details")
    op.execute("ALTER TABLE source_items DROP COLUMN category")
