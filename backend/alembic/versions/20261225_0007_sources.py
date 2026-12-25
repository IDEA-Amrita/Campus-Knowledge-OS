"""Track institutional sources and every item found in them."""
from alembic import op
from sqlalchemy import text


revision = "20261225_0007"
down_revision = "20261224_0006"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE sources (
            key varchar(50) PRIMARY KEY,
            enabled boolean NOT NULL DEFAULT false,
            interval_hours integer NOT NULL DEFAULT 24 CHECK (interval_hours BETWEEN 1 AND 720),
            status varchar(16) NOT NULL DEFAULT 'idle' CHECK (status IN ('idle','queued','running','failed')),
            last_error text,
            last_started_at timestamptz,
            last_succeeded_at timestamptz
        )
    """)
    op.execute("""
        CREATE TABLE source_items (
            id uuid PRIMARY KEY,
            source_key varchar(50) NOT NULL REFERENCES sources(key),
            url text NOT NULL,
            title varchar(500) NOT NULL,
            doc_type varchar(20) NOT NULL,
            published_on date,
            department_code varchar(20),
            regulation_year varchar(10),
            state varchar(16) NOT NULL DEFAULT 'discovered' CHECK (state IN ('discovered','imported','failed')),
            error text,
            document_id uuid REFERENCES documents(id) ON DELETE SET NULL,
            content_hash char(64),
            etag text,
            last_modified text,
            first_seen_at timestamptz NOT NULL DEFAULT now(),
            last_seen_at timestamptz NOT NULL DEFAULT now(),
            fetched_at timestamptz,
            UNIQUE (source_key, url)
        )
    """)
    op.execute("CREATE INDEX ix_source_items_state ON source_items(source_key, doc_type, state)")
    # "All departments" was stored as a JSON null, which the access rules read as no department.
    op.execute("UPDATE documents SET permitted_departments=NULL WHERE permitted_departments='null'::jsonb")
    has_application_role = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='campusos_app')")
    )
    if has_application_role:
        op.execute("GRANT SELECT, INSERT, UPDATE ON sources, source_items TO campusos_app")


def downgrade():
    op.execute("DROP TABLE source_items")
    op.execute("DROP TABLE sources")
