"""Store each passage's search words, so ranking does not rebuild them for every question."""
from alembic import op


revision = "20261225_0010"
down_revision = "20261225_0009"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE chunks ADD COLUMN search_text tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED")
    op.execute("CREATE INDEX ix_chunks_search_text ON chunks USING gin (search_text)")
    op.execute("DROP INDEX IF EXISTS idx_chunks_fts")


def downgrade():
    op.execute("CREATE INDEX IF NOT EXISTS idx_chunks_fts ON chunks USING gin (to_tsvector('english', content))")
    op.execute("DROP INDEX ix_chunks_search_text")
    op.execute("ALTER TABLE chunks DROP COLUMN search_text")
