"""Tests that a student adds for themselves, when nobody posted them for the class.

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("class_updates", sa.Column("only_for", sa.Uuid()))
    op.create_foreign_key(
        op.f("fk_class_updates_only_for"), "class_updates", "users", ["only_for"], ["id"], ondelete="CASCADE"
    )
    op.create_index(op.f("idx_class_updates_only_for"), "class_updates", ["only_for"])


def downgrade() -> None:
    # Without the column these rows would be shown to the whole class.
    op.execute("DELETE FROM class_updates WHERE only_for IS NOT NULL")
    op.drop_column("class_updates", "only_for")
