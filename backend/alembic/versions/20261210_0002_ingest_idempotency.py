"""Make extracted PYQ questions idempotent across ingestion retries."""
from alembic import op


revision = "20261210_0002"
down_revision = "20261209_0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        WITH ranked AS (
          SELECT id,
                 first_value(id) OVER identity_order AS keep_id,
                 row_number() OVER identity_order AS duplicate_rank
          FROM pyq_questions
          WINDOW identity_order AS (
            PARTITION BY paper_id, COALESCE(question_number,''), COALESCE(sub_question,''),
                         COALESCE(page_number,0), md5(question_text)
            ORDER BY created_at,id
          )
        )
        UPDATE pyq_questions child SET parent_question_id=ranked.keep_id
        FROM ranked WHERE child.parent_question_id=ranked.id AND ranked.duplicate_rank>1
    """)
    op.execute("""
        WITH ranked AS (
          SELECT id,
                 row_number() OVER (
                   PARTITION BY paper_id, COALESCE(question_number,''), COALESCE(sub_question,''),
                                COALESCE(page_number,0), md5(question_text)
                   ORDER BY created_at,id
                 ) AS duplicate_rank
          FROM pyq_questions
        )
        DELETE FROM pyq_questions question USING ranked
        WHERE question.id=ranked.id AND ranked.duplicate_rank>1
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_pyq_questions_ingest_identity
        ON pyq_questions (paper_id, (COALESCE(question_number,'')), (COALESCE(sub_question,'')),
                          (COALESCE(page_number,0)), (md5(question_text)))
    """)


def downgrade():
    op.execute("DROP INDEX IF EXISTS uq_pyq_questions_ingest_identity")
