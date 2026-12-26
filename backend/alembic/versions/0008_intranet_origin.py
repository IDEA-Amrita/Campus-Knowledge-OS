"""Documents can come from the regular check of the campus intranet.

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _allow(origins: tuple[str, ...]) -> None:
    op.drop_constraint(op.f("ck_documents_source_origin"), "documents", type_="check")
    op.create_check_constraint(op.f("ck_documents_source_origin"), "documents", f"source_origin IN {origins}")


def upgrade() -> None:
    _allow(("admin_upload", "watched_folder", "cli_seed", "intranet"))


def downgrade() -> None:
    op.execute("UPDATE documents SET source_origin = 'cli_seed' WHERE source_origin = 'intranet'")
    _allow(("admin_upload", "watched_folder", "cli_seed"))
