"""Allow the full names of elective baskets."""
from alembic import op


revision = "20261225_0008"
down_revision = "20261225_0007"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE curriculum_courses ALTER COLUMN elective_group_id TYPE varchar(120)")


def downgrade():
    op.execute("ALTER TABLE curriculum_courses ALTER COLUMN elective_group_id TYPE varchar(30) USING left(elective_group_id,30)")
