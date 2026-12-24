"""Distinguish extracted text from semantically indexed documents."""
from alembic import op


revision = "20261214_0004"
down_revision = "20261210_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check")
    op.execute("""
        ALTER TABLE documents ADD CONSTRAINT documents_status_check
        CHECK (status IN ('pending','processing','text_extracted','indexed','failed','discarded'))
    """)


def downgrade():
    # Documents still in text_extracted must map to failed before restoring the old constraint.
    op.execute("UPDATE documents SET status='failed' WHERE status='text_extracted'")
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check")
    op.execute("""
        ALTER TABLE documents ADD CONSTRAINT documents_status_check
        CHECK (status IN ('pending','processing','indexed','failed','discarded'))
    """)
