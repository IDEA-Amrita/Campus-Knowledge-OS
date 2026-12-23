"""Make notice extraction idempotent and persist failed storage cleanup."""
from alembic import op
from sqlalchemy import text


revision = "20261223_0005"
down_revision = "20261214_0004"
branch_labels = None
depends_on = None


def upgrade():
    # Keep one canonical action for each notice and normalized description.
    # Preserve verification details on the retained row and keep calendar
    # events by moving one link to the canonical action and clearing any
    # additional links (the event records themselves remain untouched).
    op.execute("""
        WITH ranked_actions AS (
          SELECT id, notice_id,
                 first_value(id) OVER identity_order AS keep_id,
                 row_number() OVER identity_order AS duplicate_rank
          FROM notice_actions
          WINDOW identity_order AS (
            PARTITION BY notice_id, regexp_replace(lower(btrim(action_description)), '[[:space:]]+', ' ', 'g')
            ORDER BY id
          )
        ), event_links AS (
          SELECT e.id, a.keep_id,
                 row_number() OVER (PARTITION BY a.keep_id ORDER BY e.created_at,e.id) AS event_rank
          FROM calendar_events e
          JOIN ranked_actions a ON a.id=e.notice_action_id
        )
        UPDATE calendar_events e
        SET notice_action_id=NULL
        FROM event_links links
        WHERE e.id=links.id AND links.event_rank>1
    """)
    # Clear duplicate links first so the existing unique constraint is never
    # transiently violated while the retained link is moved to the canonical ID.
    op.execute("""
        WITH ranked_actions AS (
          SELECT id, first_value(id) OVER identity_order AS keep_id
          FROM notice_actions
          WINDOW identity_order AS (
            PARTITION BY notice_id, regexp_replace(lower(btrim(action_description)), '[[:space:]]+', ' ', 'g') ORDER BY id
          )
        )
        UPDATE calendar_events e
        SET notice_action_id=a.keep_id
        FROM ranked_actions a
        WHERE e.notice_action_id=a.id AND e.notice_action_id IS DISTINCT FROM a.keep_id
    """)
    op.execute("""
        WITH ranked_actions AS (
          SELECT id,
                 first_value(id) OVER identity_order AS keep_id,
                 row_number() OVER identity_order AS duplicate_rank
          FROM notice_actions
          WINDOW identity_order AS (
            PARTITION BY notice_id, regexp_replace(lower(btrim(action_description)), '[[:space:]]+', ' ', 'g')
            ORDER BY id
          )
        ), merged AS (
          SELECT a.keep_id,
                 max(n.deadline) AS fallback_deadline,
                 bool_or(n.deadline_verified) AS any_verified,
                 (array_agg(n.verified_by ORDER BY n.verified_at DESC NULLS LAST)
                    FILTER (WHERE n.deadline_verified AND n.verified_by IS NOT NULL))[1] AS verified_by,
                 max(n.verified_at) FILTER (WHERE n.deadline_verified) AS verified_at
          FROM ranked_actions a
          JOIN notice_actions n ON n.id=a.id
          GROUP BY a.keep_id
        )
        UPDATE notice_actions kept
        SET deadline=COALESCE(kept.deadline,merged.fallback_deadline),
            deadline_verified=kept.deadline_verified OR merged.any_verified,
            verified_by=COALESCE(kept.verified_by,merged.verified_by),
            verified_at=COALESCE(kept.verified_at,merged.verified_at)
        FROM merged
        WHERE kept.id=merged.keep_id
    """)
    op.execute("""
        WITH ranked AS (
          SELECT id,
                 row_number() OVER (
                   PARTITION BY notice_id, regexp_replace(lower(btrim(action_description)), '[[:space:]]+', ' ', 'g') ORDER BY id
                 ) AS duplicate_rank
          FROM notice_actions
        )
        DELETE FROM notice_actions action USING ranked
        WHERE action.id=ranked.id AND ranked.duplicate_rank>1
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_notice_actions_identity
        ON notice_actions(notice_id, (regexp_replace(lower(btrim(action_description)), '[[:space:]]+', ' ', 'g')))
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS storage_cleanup_outbox (
            storage_key char(64) PRIMARY KEY,
            available_at timestamptz NOT NULL DEFAULT now(),
            attempts integer NOT NULL DEFAULT 0,
            last_error text,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_storage_cleanup_key CHECK (storage_key ~ '^[0-9a-f]{64}$')
        )
    """)
    has_application_role = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='campusos_app')")
    )
    if has_application_role:
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON storage_cleanup_outbox TO campusos_app")


def downgrade():
    op.execute("DROP TABLE IF EXISTS storage_cleanup_outbox")
    op.execute("DROP INDEX IF EXISTS uq_notice_actions_identity")
