"""Word search and printed order for questions; papers can be for every branch.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("pyq_papers", "branch", existing_type=sa.String(50), nullable=True)
    op.add_column("pyq_questions", sa.Column("position", sa.SmallInteger(), server_default="0", nullable=False))
    op.add_column(
        "pyq_questions",
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', question_text)", persisted=True),
            nullable=False,
        ),
    )
    op.create_index("idx_pyq_questions_search", "pyq_questions", ["search"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("idx_pyq_questions_search", table_name="pyq_questions")
    op.drop_column("pyq_questions", "search")
    op.drop_column("pyq_questions", "position")
    op.execute("UPDATE pyq_papers SET branch = '' WHERE branch IS NULL")
    op.alter_column("pyq_papers", "branch", existing_type=sa.String(50), nullable=False)
