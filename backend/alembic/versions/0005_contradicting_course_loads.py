"""Where a curriculum prints the hours and credits of a course differently in a second place."""

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("curriculum_courses", sa.Column("other_load", sa.String(20)))
    op.add_column("curriculum_courses", sa.Column("other_load_page", sa.Integer()))


def downgrade() -> None:
    op.drop_column("curriculum_courses", "other_load_page")
    op.drop_column("curriculum_courses", "other_load")
