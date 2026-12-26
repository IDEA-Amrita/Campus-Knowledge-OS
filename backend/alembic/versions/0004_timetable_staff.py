"""who teaches each class, and the page that says so"""

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("timetable_entries", sa.Column("faculty", sa.String(length=255), nullable=True))
    op.add_column("timetable_entries", sa.Column("helpers", sa.String(length=255), nullable=True))
    op.add_column("timetable_entries", sa.Column("details_page", sa.SmallInteger(), server_default="1", nullable=False))


def downgrade() -> None:
    op.drop_column("timetable_entries", "details_page")
    op.drop_column("timetable_entries", "helpers")
    op.drop_column("timetable_entries", "faculty")
