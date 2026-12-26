"""Updates for one class, and the section and class representatives they need.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("section", sa.String(10)))
    op.add_column("users", sa.Column("is_class_rep", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table(
        "class_updates",
        sa.Column("department_code", sa.String(20), nullable=False),
        sa.Column("batch_year", sa.SmallInteger(), nullable=False),
        sa.Column("section", sa.String(10)),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("course_code", sa.String(30)),
        sa.Column("course_name", sa.String(255)),
        sa.Column("topics", sa.Text()),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("due_time", sa.Time()),
        sa.Column("venue", sa.String(100)),
        sa.Column("details", sa.Text()),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        sa.Column("posted_by", sa.Uuid()),
        sa.Column("posted_name", sa.String(255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('evaluation', 'assignment', 'class_change', 'other')", name=op.f("ck_class_updates_kind")
        ),
        sa.CheckConstraint("status IN ('active', 'withdrawn')", name=op.f("ck_class_updates_status")),
        sa.ForeignKeyConstraint(
            ["posted_by"], ["users.id"], name=op.f("fk_class_updates_posted_by"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_class_updates")),
    )
    op.create_index("idx_class_updates_class", "class_updates", ["department_code", "batch_year", "due_date"])
    op.create_index(op.f("idx_class_updates_posted_by"), "class_updates", ["posted_by"])


def downgrade() -> None:
    op.drop_table("class_updates")
    op.drop_column("users", "is_class_rep")
    op.drop_column("users", "section")
