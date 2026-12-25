"""Let the application drop its own misread courses, and nothing else.

The application role may not delete from curriculum_courses, because the table
also holds rows people verified. This function removes only unverified rows of
one document.
"""
from alembic import op


revision = "20261225_0011"
down_revision = "20261225_0010"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE FUNCTION remove_stale_courses(source_document uuid, current_codes text[]) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE removed integer;
        BEGIN
            UPDATE public.course_prerequisites SET prerequisite_course_id = NULL WHERE prerequisite_course_id IN (
                SELECT id FROM public.curriculum_courses
                WHERE document_id = source_document AND verified IS NOT TRUE AND course_code <> ALL (current_codes));
            DELETE FROM public.curriculum_courses
            WHERE document_id = source_document AND verified IS NOT TRUE AND course_code <> ALL (current_codes);
            GET DIAGNOSTICS removed = ROW_COUNT;
            RETURN removed;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION remove_stale_courses(uuid, text[]) FROM PUBLIC")
    if op.get_bind().exec_driver_sql("SELECT 1 FROM pg_roles WHERE rolname='campusos_app'").scalar():
        op.execute("GRANT EXECUTE ON FUNCTION remove_stale_courses(uuid, text[]) TO campusos_app")


def downgrade():
    op.execute("DROP FUNCTION remove_stale_courses(uuid, text[])")
