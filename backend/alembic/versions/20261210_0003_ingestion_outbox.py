"""Add a durable outbox for document ingestion dispatch."""
from alembic import op


revision = "20261210_0003"
down_revision = "20261210_0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS ingestion_outbox (
            processing_job_id uuid PRIMARY KEY REFERENCES processing_jobs(id) ON DELETE CASCADE,
            available_at timestamptz NOT NULL DEFAULT now(),
            dispatched_at timestamptz,
            attempts integer NOT NULL DEFAULT 0,
            last_error text,
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_ingestion_outbox_available
        ON ingestion_outbox(available_at) WHERE dispatched_at IS NULL
    """)
    # Adopt pending work created before the outbox existed so it is recovered
    # during the first dispatcher cycle after the application is upgraded.
    op.execute("""
        INSERT INTO ingestion_outbox(processing_job_id)
        SELECT id FROM processing_jobs WHERE status IN ('pending','processing')
        ON CONFLICT (processing_job_id) DO NOTHING
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS ingestion_outbox")
