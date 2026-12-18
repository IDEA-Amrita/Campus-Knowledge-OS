# Database Schema

> **Document Status:** Design Specification — not yet implemented.
>
> This document describes the target PostgreSQL schema for Campus Knowledge OS. No migrations have been written yet. The schema will be implemented and versioned via Alembic during Phase 0 and Phase 1.

---

## Table of Contents

- [Design Principles](#design-principles)
- [Extensions](#extensions)
- [Schema: Identity and Permissions](#schema-identity-and-permissions)
- [Schema: Document Management](#schema-document-management)
- [Schema: Curriculum Records](#schema-curriculum-records)
- [Schema: Notice Records](#schema-notice-records)
- [Schema: PYQ Records](#schema-pyq-records)
- [Schema: Chunk and Embedding Storage](#schema-chunk-and-embedding-storage)
- [Schema: Audit and Verification](#schema-audit-and-verification)
- [Indexing Strategy](#indexing-strategy)
- [Migration Notes](#migration-notes)

---

## Design Principles

1. **Single database:** One PostgreSQL instance with the pgvector extension. No separate vector database.
2. **Structured data in typed columns, semantic content in embeddings:** Credit values, dates, roles, and codes are relational columns. Chunk text is embedded into vector columns.
3. **Access control at the row level:** Every document carries permission fields (`permitted_roles`, `permitted_departments`) consulted before any associated content is retrieved.
4. **Audit by design:** All significant events (ingestion, verification, query, access) produce an `audit_log` record.
5. **Embedding dimension is fixed at schema creation:** The `vector(N)` column dimension must be determined before the first migration is applied. Changing it requires dropping and recreating the column.

---

## Extensions

```sql
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- for title similarity in notice revision detection
```

---

## Schema: Identity and Permissions

### `users`

```sql
CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email           VARCHAR(255) NOT NULL UNIQUE,
    hashed_password VARCHAR(255) NOT NULL,
    role            VARCHAR(50)  NOT NULL CHECK (role IN ('student', 'faculty', 'department_admin', 'platform_admin')),
    department_code VARCHAR(20),
    regulation_year VARCHAR(10),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_users_email ON users (email);
CREATE INDEX idx_users_role ON users (role);
```

---

## Schema: Document Management

### `documents`

The central record for every ingested file, regardless of type.

```sql
CREATE TABLE documents (
    id                   UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    filename             VARCHAR(500) NOT NULL,
    sha256_hash          VARCHAR(64)  NOT NULL UNIQUE,
    doc_type             VARCHAR(50)  NOT NULL CHECK (doc_type IN ('curriculum', 'notice', 'pyq')),
    status               VARCHAR(50)  NOT NULL DEFAULT 'pending'
                           CHECK (status IN ('pending', 'processing', 'text_extracted', 'indexed', 'failed', 'discarded')),
    file_size_bytes      BIGINT,
    page_count           INT,
    uploaded_by          UUID REFERENCES users(id),
    ingested_at          TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    permitted_roles      JSONB NOT NULL DEFAULT '["student","faculty","department_admin","platform_admin"]',
    permitted_departments JSONB,          -- NULL means all departments permitted
    error_message        TEXT           -- populated on status = 'failed'
);

CREATE INDEX idx_documents_sha256 ON documents (sha256_hash);
CREATE INDEX idx_documents_doc_type ON documents (doc_type);
CREATE INDEX idx_documents_status ON documents (status);
```

---

## Schema: Curriculum Records

### `curriculum_courses`

One row per course extracted from a curriculum document.

```sql
CREATE TABLE curriculum_courses (
    id                UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id       UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    course_code       VARCHAR(20)  NOT NULL,
    course_name       VARCHAR(255) NOT NULL,
    lecture_hours     SMALLINT,
    tutorial_hours    SMALLINT,
    practical_hours   SMALLINT,
    credits           SMALLINT,
    course_type       VARCHAR(20) CHECK (course_type IN ('core', 'PE', 'NPE', 'audit', 'mandatory')),
    semester          SMALLINT,
    regulation_year   VARCHAR(10),
    department_code   VARCHAR(20),
    elective_group_id VARCHAR(20),   -- e.g., "PE-I", "NPE-II"; NULL for core courses
    prerequisites_raw TEXT,          -- raw text before structured linking
    source_page       INT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX idx_curriculum_course_identity
    ON curriculum_courses (course_code, regulation_year, department_code);
CREATE INDEX idx_curriculum_courses_semester ON curriculum_courses (semester);
CREATE INDEX idx_curriculum_courses_type ON curriculum_courses (course_type);
```

### `curriculum_prerequisites`

Prerequisite relationships between courses, extracted and structured after initial ingestion.

```sql
CREATE TABLE curriculum_prerequisites (
    id                UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    course_id         UUID NOT NULL REFERENCES curriculum_courses(id) ON DELETE CASCADE,
    prerequisite_code VARCHAR(20) NOT NULL,
    prerequisite_id   UUID REFERENCES curriculum_courses(id), -- NULL if course not found in DB
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## Schema: Notice Records

### `notices`

```sql
CREATE TABLE notices (
    id                UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id       UUID NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
    title             VARCHAR(500),
    issuing_authority VARCHAR(255),
    issue_date        DATE,
    effective_date    DATE,
    audience_scope    JSONB,              -- {"roles": [...], "departments": [...], "years": [...]}
    is_active         BOOLEAN NOT NULL DEFAULT FALSE,
    supersedes_id     UUID REFERENCES notices(id),   -- linked version chain
    admin_verified    BOOLEAN NOT NULL DEFAULT FALSE,
    verified_by       UUID REFERENCES users(id),
    verified_at       TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_notices_is_active ON notices (is_active);
CREATE INDEX idx_notices_effective_date ON notices (effective_date);
-- Trigram index for title similarity search (revision detection)
CREATE INDEX idx_notices_title_trgm ON notices USING gin (title gin_trgm_ops);
```

### `notice_extracted_actions`

Action items and deadlines extracted from notices.

```sql
CREATE TABLE notice_extracted_actions (
    id                   UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    notice_id            UUID NOT NULL REFERENCES notices(id) ON DELETE CASCADE,
    action_description   TEXT NOT NULL,
    deadline             DATE,
    deadline_verified    BOOLEAN NOT NULL DEFAULT FALSE,
    verified_by          UUID REFERENCES users(id),
    verified_at          TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## Schema: PYQ Records

### `pyq_papers`

One row per ingested question paper.

```sql
CREATE TABLE pyq_papers (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id     UUID NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
    subject_code    VARCHAR(20),
    subject_name    VARCHAR(255),
    branch          VARCHAR(50),
    regulation_year VARCHAR(10),
    academic_year   SMALLINT,            -- e.g., 2023 for 2022-23
    exam_type       VARCHAR(50) CHECK (exam_type IN ('mid_semester', 'end_semester', 'supplementary', 'model', 'other')),
    semester        SMALLINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_pyq_papers_subject ON pyq_papers (subject_code);
CREATE INDEX idx_pyq_papers_branch ON pyq_papers (branch);
CREATE INDEX idx_pyq_papers_year ON pyq_papers (academic_year);
```

### `pyq_questions`

One row per extracted question or sub-question.

```sql
CREATE TABLE pyq_questions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    paper_id        UUID NOT NULL REFERENCES pyq_papers(id) ON DELETE CASCADE,
    question_number VARCHAR(10),         -- e.g., "1", "Q2"
    sub_question    VARCHAR(10),         -- e.g., "a", "b(i)"
    question_text   TEXT NOT NULL,
    marks           SMALLINT,
    is_or_alternative BOOLEAN NOT NULL DEFAULT FALSE,
    page_number     INT,
    bbox            JSONB,               -- {"x0": float, "y0": float, "x1": float, "y1": float}
    topic_tag       VARCHAR(255),        -- linked from curriculum syllabus
    unit_number     SMALLINT,
    embedding       vector(1536),        -- dimension set at migration time
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_pyq_questions_paper ON pyq_questions (paper_id);
CREATE INDEX idx_pyq_questions_unit ON pyq_questions (unit_number);
CREATE INDEX idx_pyq_questions_marks ON pyq_questions (marks);
-- IVFFlat index for approximate nearest neighbour search
CREATE INDEX idx_pyq_questions_embedding ON pyq_questions
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

---

## Schema: Chunk and Embedding Storage

### `curriculum_chunks`

```sql
CREATE TABLE curriculum_chunks (
    id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id  UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    course_id    UUID REFERENCES curriculum_courses(id),
    content      TEXT NOT NULL,
    chunk_type   VARCHAR(50) CHECK (chunk_type IN ('course_summary', 'syllabus_unit', 'elective_group_summary', 'general')),
    page_number  INT,
    metadata     JSONB NOT NULL DEFAULT '{}',  -- regulation, dept, semester, course_code, unit_number, etc.
    embedding    vector(1536),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_curriculum_chunks_document ON curriculum_chunks (document_id);
CREATE INDEX idx_curriculum_chunks_course ON curriculum_chunks (course_id);
CREATE INDEX idx_curriculum_chunks_embedding ON curriculum_chunks
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

### `notice_chunks`

```sql
CREATE TABLE notice_chunks (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    notice_id   UUID NOT NULL REFERENCES notices(id) ON DELETE CASCADE,
    content     TEXT NOT NULL,
    page_number INT,
    metadata    JSONB NOT NULL DEFAULT '{}',
    embedding   vector(1536),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_notice_chunks_notice ON notice_chunks (notice_id);
CREATE INDEX idx_notice_chunks_embedding ON notice_chunks
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

---

## Schema: Audit and Verification

### `audit_log`

Write-once audit trail for all significant system events.

```sql
CREATE TABLE audit_log (
    id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id      UUID REFERENCES users(id),
    action       VARCHAR(100) NOT NULL,    -- e.g., 'document.ingested', 'notice.verified', 'query.executed'
    entity_type  VARCHAR(50),              -- 'document' | 'notice' | 'curriculum_course' | 'pyq_question'
    entity_id    UUID,
    context      JSONB,                    -- action-specific detail (e.g., query text, filters applied)
    ip_address   INET,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_log_user ON audit_log (user_id);
CREATE INDEX idx_audit_log_action ON audit_log (action);
CREATE INDEX idx_audit_log_entity ON audit_log (entity_type, entity_id);
CREATE INDEX idx_audit_log_created ON audit_log (created_at DESC);
```

---

## Indexing Strategy

| Index | Type | Purpose |
|---|---|---|
| `sha256_hash` on `documents` | B-tree unique | Fast deduplication check on ingestion |
| `email` on `users` | B-tree unique | Login lookup |
| `title gin_trgm_ops` on `notices` | GIN trigram | Notice revision detection similarity search |
| `embedding vector_cosine_ops` on chunk tables | IVFFlat | Approximate nearest neighbour search |
| `(course_code, regulation_year, department_code)` on `curriculum_courses` | B-tree unique | Exact course lookup |

The IVFFlat index on embedding columns requires at least `lists * 30` rows in the table before it becomes beneficial. For small datasets (< 10,000 chunks), a sequential scan may outperform the ANN index; the index will be rebuilt as data volume grows.

---

## Migration Notes

- All schema changes are managed via Alembic (`alembic/`).
- The `vector(N)` dimension (default: 1536 for OpenAI `text-embedding-3-small`) must be agreed upon and set before the first migration is applied. It cannot be changed without dropping and recreating the column.
- If the embedding model changes (and dimensions change), all existing embeddings must be regenerated and stored with the new dimension. This is an operational concern for future phases.
- The IVFFlat index requires the `lists` parameter to be tuned as data volume grows (rule of thumb: `lists ≈ sqrt(row_count)`).
