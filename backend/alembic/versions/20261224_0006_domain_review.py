"""Add notice review state, course review state, and syllabus units."""
from alembic import op
from sqlalchemy import text


revision = "20261224_0006"
down_revision = "20261223_0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE notices
          ADD COLUMN IF NOT EXISTS review_status varchar(16) NOT NULL DEFAULT 'pending',
          ADD COLUMN IF NOT EXISTS rejection_reason text
    """)
    op.execute("UPDATE notices SET review_status='approved' WHERE admin_verified")
    op.execute("""
        UPDATE notices n SET review_status='rejected', rejection_reason=d.error_message
        FROM documents d
        WHERE d.id=n.document_id AND NOT n.admin_verified AND d.error_code='NOTICE_REJECTED'
    """)
    op.execute("""
        ALTER TABLE notices ADD CONSTRAINT ck_notices_review_status
        CHECK (review_status IN ('pending','approved','rejected'))
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_notices_review_status ON notices(review_status)")

    # Rows present before this migration were entered through the admin import
    # API, so they keep their standing. Rows written by the parser start
    # unverified; the worker sets this explicitly.
    op.execute("ALTER TABLE curriculum_courses ADD COLUMN IF NOT EXISTS verified boolean NOT NULL DEFAULT true")
    # Prerequisites usually sit on the syllabus page, not the page of the course table.
    op.execute("ALTER TABLE curriculum_courses ADD COLUMN IF NOT EXISTS prerequisites_page integer")
    op.execute("""
        CREATE TABLE IF NOT EXISTS course_units (
            id uuid PRIMARY KEY,
            course_id uuid NOT NULL REFERENCES curriculum_courses(id) ON DELETE CASCADE,
            unit_number smallint NOT NULL CHECK (unit_number > 0),
            title varchar(500),
            content text NOT NULL,
            source_page integer CHECK (source_page IS NULL OR source_page > 0),
            UNIQUE (course_id, unit_number)
        )
    """)
    # Supports the per-account and per-address login throttle.
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_audit_login_failures ON audit_log(created_at)
        WHERE action='auth.login_failed'
    """)
    has_application_role = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='campusos_app')")
    )
    if has_application_role:
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON course_units TO campusos_app")
        # Reprocessing a document removes passages it no longer produces.
        op.execute("GRANT DELETE ON chunks TO campusos_app")


def downgrade():
    op.execute("DROP INDEX IF EXISTS ix_audit_login_failures")
    op.execute("DROP TABLE IF EXISTS course_units")
    op.execute("ALTER TABLE curriculum_courses DROP COLUMN IF EXISTS prerequisites_page, DROP COLUMN IF EXISTS verified")
    op.execute("DROP INDEX IF EXISTS ix_notices_review_status")
    op.execute("ALTER TABLE notices DROP CONSTRAINT IF EXISTS ck_notices_review_status")
    op.execute("ALTER TABLE notices DROP COLUMN IF EXISTS rejection_reason, DROP COLUMN IF EXISTS review_status")
