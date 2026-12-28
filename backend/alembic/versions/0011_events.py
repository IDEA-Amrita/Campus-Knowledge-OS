"""Events read from mails.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _key() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "mail_senders",
        sa.Column("address", sa.String(320), nullable=False),
        sa.Column("trusted", sa.Boolean(), nullable=False),
        sa.Column("decided_by", sa.Uuid()),
        sa.Column("decided_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_mail_senders_decided_by"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("address", name=op.f("pk_mail_senders")),
    )
    op.create_table(
        "event_mails",
        sa.Column("message_key", sa.String(64), nullable=False),
        sa.Column("sender", sa.String(320), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(200)),
        sa.Column("tries", sa.SmallInteger(), server_default="0", nullable=False),
        *_key(),
        sa.CheckConstraint("status IN ('held', 'new', 'read', 'skipped')", name=op.f("ck_event_mails_status")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_mails")),
        sa.UniqueConstraint("message_key", name=op.f("uq_event_mails_message_key")),
    )
    op.create_index("idx_event_mails_status", "event_mails", ["status", "received_at"])
    op.create_table(
        "events",
        sa.Column("mail_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("starts_on", sa.Date()),
        sa.Column("ends_on", sa.Date()),
        sa.Column("starts_at", sa.Time()),
        sa.Column("register_by", sa.Date()),
        sa.Column("when_text", sa.String(200)),
        sa.Column("venue", sa.String(200)),
        sa.Column("organiser", sa.String(200)),
        sa.Column("eligibility", sa.String(300)),
        sa.Column("link", sa.Text()),
        sa.Column("current_until", sa.Date(), nullable=False),
        sa.Column("hidden", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        *_key(),
        sa.CheckConstraint(
            "kind IN ('hackathon', 'workshop', 'talk', 'competition', 'placement', 'fest', 'course', 'announcement',"
            " 'other')",
            name=op.f("ck_events_kind"),
        ),
        sa.ForeignKeyConstraint(["mail_id"], ["event_mails.id"], name=op.f("fk_events_mail_id"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
    )
    for column in ("mail_id", "starts_on", "current_until"):
        op.create_index(op.f(f"idx_events_{column}"), "events", [column])


def downgrade() -> None:
    op.drop_table("events")
    op.drop_table("event_mails")
    op.drop_table("mail_senders")
