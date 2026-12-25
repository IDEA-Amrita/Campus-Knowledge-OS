"""Search inside notices, and where each notice action was printed."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notices", sa.Column("reference_number", sa.String(120)))
    op.add_column("notice_extracted_actions", sa.Column("deadline_time", sa.Time()))
    op.add_column("notice_extracted_actions", sa.Column("page_number", sa.Integer()))
    op.add_column("notice_extracted_actions", sa.Column("source_text", sa.Text()))
    op.add_column("notice_chunks", sa.Column("section", sa.String(255)))
    op.add_column(
        "notice_chunks",
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
            nullable=False,
        ),
    )
    op.create_index("idx_notice_chunks_search", "notice_chunks", ["search"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("idx_notice_chunks_search", table_name="notice_chunks", postgresql_using="gin")
    op.drop_column("notice_chunks", "search")
    op.drop_column("notice_chunks", "section")
    op.drop_column("notice_extracted_actions", "source_text")
    op.drop_column("notice_extracted_actions", "page_number")
    op.drop_column("notice_extracted_actions", "deadline_time")
    op.drop_column("notices", "reference_number")
