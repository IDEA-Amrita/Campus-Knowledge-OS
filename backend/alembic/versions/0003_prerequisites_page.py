"""the page that states a course's prerequisites"""

import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("curriculum_courses", sa.Column("prerequisites_page", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("curriculum_courses", "prerequisites_page")
