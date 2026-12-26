"""What each student has finished of a study plan, and lab evaluations as a kind of question paper.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

BEFORE = ("mid_semester", "end_semester", "supplementary", "model", "other")
AFTER = ("mid_semester", "end_semester", "lab_evaluation", "supplementary", "model", "other")
NAME = op.f("ck_pyq_papers_exam_type")


def _allow(kinds: tuple[str, ...]) -> None:
    op.drop_constraint(NAME, "pyq_papers", type_="check")
    op.create_check_constraint(NAME, "pyq_papers", f"exam_type IN {kinds}")


def upgrade() -> None:
    _allow(AFTER)
    op.create_table(
        "study_topics",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("task", sa.String(300), nullable=False),
        sa.Column("topic", sa.String(300), nullable=False),
        sa.Column("planned_for", sa.Date()),
        sa.Column("done_on", sa.Date()),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_study_topics_user_id"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_study_topics")),
    )
    op.create_index("idx_study_topics_once", "study_topics", ["user_id", "task", "topic"], unique=True)


def downgrade() -> None:
    op.drop_table("study_topics")
    op.execute("UPDATE pyq_papers SET exam_type = 'other' WHERE exam_type = 'lab_evaluation'")
    _allow(BEFORE)
