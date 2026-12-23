CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS users (
  id uuid PRIMARY KEY,
  email varchar(255) NOT NULL UNIQUE,
  hashed_password varchar(255) NOT NULL,
  role varchar(32) NOT NULL CHECK(role IN ('student','faculty','department_admin','platform_admin')),
  department_code varchar(20), regulation_year varchar(10), is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (lower(email));
CREATE TABLE IF NOT EXISTS auth_sessions (
  jti uuid PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
  id uuid PRIMARY KEY,
  filename varchar(500) NOT NULL,
  sha256_hash char(64) NOT NULL UNIQUE,
  doc_type varchar(32) NOT NULL CHECK (doc_type IN ('curriculum','notice','pyq','campus','other')),
  status varchar(24) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','text_extracted','indexed','failed','discarded')),
  content_type varchar(255) NOT NULL,
  file_size_bytes bigint NOT NULL CHECK (file_size_bytes >= 0),
  storage_key text NOT NULL,
  metadata jsonb NOT NULL DEFAULT '{}',
  permitted_roles jsonb NOT NULL DEFAULT '["student","faculty","department_admin","platform_admin"]',
  permitted_departments jsonb,
  error_code varchar(100),
  error_message text,
  uploaded_by uuid REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_type ON documents(doc_type);

CREATE TABLE IF NOT EXISTS document_versions (
  id uuid PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version_number integer NOT NULL CHECK(version_number > 0),
  sha256_hash char(64) NOT NULL,
  metadata jsonb NOT NULL DEFAULT '{}',
  parser_version varchar(100),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(document_id, version_number)
);
CREATE TABLE IF NOT EXISTS processing_jobs (
  id uuid PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version_id uuid NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  stage varchar(80) NOT NULL DEFAULT 'queued',
  status varchar(24) NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','processing','completed','failed')),
  attempts integer NOT NULL DEFAULT 0,
  error_code varchar(100),
  error_message text,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ingestion_outbox (
  processing_job_id uuid PRIMARY KEY REFERENCES processing_jobs(id) ON DELETE CASCADE,
  available_at timestamptz NOT NULL DEFAULT now(),
  dispatched_at timestamptz,
  attempts integer NOT NULL DEFAULT 0,
  last_error text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ingestion_outbox_available
  ON ingestion_outbox(available_at) WHERE dispatched_at IS NULL;
CREATE TABLE IF NOT EXISTS chunks (
  id uuid PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version_id uuid NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  ordinal integer NOT NULL CHECK(ordinal >= 0),
  chunk_type varchar(50) NOT NULL DEFAULT 'general',
  content text NOT NULL,
  page_number integer CHECK(page_number IS NULL OR page_number > 0),
  section varchar(500),
  metadata jsonb NOT NULL DEFAULT '{}',
  embedding vector(1536),
  embedding_model varchar(200),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(version_id, ordinal)
);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id);
CREATE INDEX IF NOT EXISTS idx_chunks_version ON chunks(version_id);
CREATE INDEX IF NOT EXISTS idx_chunks_fts ON chunks USING gin (to_tsvector('english', content));
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL;

CREATE TABLE IF NOT EXISTS curriculum_courses (
  id uuid PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  course_code varchar(30) NOT NULL,
  course_name varchar(255) NOT NULL,
  lecture_hours smallint, tutorial_hours smallint, practical_hours smallint, credits smallint,
  course_type varchar(20), semester smallint, regulation_year varchar(10), department_code varchar(20),
  elective_group_id varchar(30), prerequisites_raw text, source_page integer,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK(course_type IS NULL OR course_type IN ('core','PE','NPE','audit','mandatory')),
  CHECK(semester IS NULL OR semester BETWEEN 1 AND 12),
  UNIQUE(course_code, regulation_year, department_code, document_id)
);
CREATE TABLE IF NOT EXISTS course_prerequisites (
  id uuid PRIMARY KEY,
  course_id uuid NOT NULL REFERENCES curriculum_courses(id) ON DELETE CASCADE,
  prerequisite_code varchar(30) NOT NULL,
  prerequisite_course_id uuid REFERENCES curriculum_courses(id),
  UNIQUE(course_id,prerequisite_code)
);

CREATE TABLE IF NOT EXISTS notices (
  id uuid PRIMARY KEY,
  document_id uuid NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
  title varchar(500), issuing_authority varchar(255), issue_date date, effective_date date, expiry_date date,
  audience_scope jsonb NOT NULL DEFAULT '{}', is_active boolean NOT NULL DEFAULT false,
  supersedes_id uuid REFERENCES notices(id), admin_verified boolean NOT NULL DEFAULT false,
  verified_by uuid REFERENCES users(id), verified_at timestamptz, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS notice_actions (
  id uuid PRIMARY KEY,
  notice_id uuid NOT NULL REFERENCES notices(id) ON DELETE CASCADE,
  action_description text NOT NULL,
  deadline date,
  deadline_verified boolean NOT NULL DEFAULT false,
  verified_by uuid REFERENCES users(id),
  verified_at timestamptz
);
CREATE TABLE IF NOT EXISTS pyq_papers (
  id uuid PRIMARY KEY,
  document_id uuid NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
  subject_code varchar(30), subject_name varchar(255), branch varchar(50), regulation_year varchar(10),
  academic_year smallint, exam_type varchar(50), semester smallint,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK(exam_type IS NULL OR exam_type IN ('mid_semester','end_semester','supplementary','model','other'))
);
CREATE TABLE IF NOT EXISTS pyq_questions (
  id uuid PRIMARY KEY,
  paper_id uuid NOT NULL REFERENCES pyq_papers(id) ON DELETE CASCADE,
  parent_question_id uuid REFERENCES pyq_questions(id) ON DELETE CASCADE,
  question_number varchar(20), sub_question varchar(20), question_text text NOT NULL, marks smallint,
  is_or_alternative boolean NOT NULL DEFAULT false, page_number integer, bbox jsonb,
  topic_tag varchar(255), unit_number smallint, embedding vector(1536), embedding_model varchar(200),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_pyq_questions_paper ON pyq_questions(paper_id);
CREATE INDEX IF NOT EXISTS idx_pyq_questions_marks ON pyq_questions(marks);
CREATE INDEX IF NOT EXISTS idx_pyq_questions_fts ON pyq_questions USING gin (to_tsvector('english', question_text));
CREATE INDEX IF NOT EXISTS idx_pyq_questions_embedding_hnsw ON pyq_questions USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL;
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
FROM ranked WHERE child.parent_question_id=ranked.id AND ranked.duplicate_rank>1;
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
WHERE question.id=ranked.id AND ranked.duplicate_rank>1;
CREATE UNIQUE INDEX IF NOT EXISTS uq_pyq_questions_ingest_identity
  ON pyq_questions (paper_id, (COALESCE(question_number,'')), (COALESCE(sub_question,'')),
                    (COALESCE(page_number,0)), (md5(question_text)));

CREATE TABLE IF NOT EXISTS timetable_entries (
  id uuid PRIMARY KEY,
  title varchar(255) NOT NULL,
  course_code varchar(30), department_code varchar(20), cohort varchar(80), semester smallint,
  weekday smallint NOT NULL CHECK(weekday BETWEEN 0 AND 6), starts_at time NOT NULL, ends_at time NOT NULL,
  timezone varchar(80) NOT NULL DEFAULT 'Asia/Kolkata', room varchar(100), term_start date, term_end date,
  document_id uuid REFERENCES documents(id), visibility jsonb NOT NULL DEFAULT '{}',
  CHECK(ends_at > starts_at), CHECK(term_end IS NULL OR term_start IS NULL OR term_end >= term_start)
);
CREATE TABLE IF NOT EXISTS calendar_events (
  id uuid PRIMARY KEY,
  title varchar(255) NOT NULL, description text, event_type varchar(50) NOT NULL,
  starts_at timestamptz NOT NULL, ends_at timestamptz,
  timezone varchar(80) NOT NULL DEFAULT 'Asia/Kolkata', audience_scope jsonb NOT NULL DEFAULT '{}',
  document_id uuid REFERENCES documents(id), notice_id uuid REFERENCES notices(id), notice_action_id uuid REFERENCES notice_actions(id),
  verified boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_calendar_notice_action UNIQUE(notice_action_id),
  CHECK(ends_at IS NULL OR ends_at >= starts_at)
);
CREATE TABLE IF NOT EXISTS campus_information (
  id uuid PRIMARY KEY, category varchar(80) NOT NULL, info_key varchar(160) NOT NULL,
  title varchar(255) NOT NULL, content text, data jsonb NOT NULL DEFAULT '{}',
  document_id uuid REFERENCES documents(id), visibility jsonb NOT NULL DEFAULT '{}',
  valid_from date, valid_until date, updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(category, info_key), CHECK(valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from)
);
CREATE TABLE IF NOT EXISTS audit_log (
  id uuid PRIMARY KEY, user_id uuid REFERENCES users(id), action varchar(100) NOT NULL, entity_type varchar(50), entity_id uuid,
  context jsonb NOT NULL DEFAULT '{}', request_id uuid, ip_address inet, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_log_created ON audit_log(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_timetable_scope ON timetable_entries(department_code,cohort,semester,weekday);
CREATE INDEX IF NOT EXISTS idx_calendar_start ON calendar_events(starts_at) WHERE verified=true;
CREATE INDEX IF NOT EXISTS idx_campus_category_key ON campus_information(category,info_key);

GRANT USAGE ON SCHEMA public TO campusos_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO campusos_app;
GRANT DELETE ON course_prerequisites, pyq_questions, notice_actions TO campusos_app;
REVOKE UPDATE, DELETE ON audit_log FROM campusos_app;
