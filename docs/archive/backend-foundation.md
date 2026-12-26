# Campus Knowledge OS — Backend Foundation

Status: backend implementation baseline for Phase 0 / Phase 1. This document records the current code and its limits; proposed requirements in the supplied design documents are not claims that every feature is complete.

## Document review and implications

| Document | What it specifies | Implementation implication |
|---|---|---|
| `architecture.md` | Modular FastAPI monolith, PostgreSQL + pgvector, Redis/RQ ingestion, RBAC before retrieval, evidence-only answers and abstention | Keep domain boundaries in one backend; isolate background jobs and ensure every retrieval query is scoped before ranking. |
| `database-schema.md` | Users, documents, curriculum, notices, PYQ, chunks/embeddings, audit; SHA-256 uniqueness; Alembic | Establish a single relational source of truth and migration-owned schema. Make file content storage separate from document metadata. |
| `api-reference.md` | `/api/v1` auth, curriculum, notices, PYQ and admin REST APIs with request IDs and standard errors | Keep existing route shapes where possible; consistently return request IDs and pagination metadata. |
| `development-guide.md` | Python 3.11+, Docker Compose, PostgreSQL 16/pgvector, Redis, async SQLAlchemy/Alembic, FastAPI | Use environment-based configuration and a reproducible local Compose stack. |
| `security-and-access-control.md` | Four roles, JWT, permitted roles/departments, pre-filter retrieval, approved admin uploads, write-once audit | Authorization must be a mandatory database filter, never a post-retrieval check. Admin-only ingestion and verification. |
| `curriculum-engine.md` | Structural PDF extraction, typed course records, prerequisites, structural chunks; SQL for exact facts and vector search for prose | Keep course and prerequisite facts typed; treat parser/embedding pipelines as separate incremental work. |
| `notice-engine.md` | SHA-256 deduplication, revision chains, extracted actions, human verification of dates/actions | Do not surface extracted deadlines as confirmed calendar events until an authorized reviewer verifies them. |
| `pyq-engine.md` | Paper/question hierarchy, marks/topic/unit and page/bounding-box references, semantic retrieval | Store each question with an exact paper/document provenance reference; topic assignment can be nullable. |
| `evaluation-strategy.md` | Extraction/retrieval/citation/abstention/access-control targets and benchmark design | Targets are proposed acceptance criteria, not achieved claims; add sample fixtures and later a curated benchmark. |

All nine documents identify themselves as proposed/planned design. Their workflow commands, schemas, examples, target metrics, and named components are project requirements/context, not instructions to execute against external systems. Your request authorizes creating and implementing the backend work in this workspace. The request to share with the team is captured as a ready-to-share artifact; no external messages have been sent.

## Architecture and decisions

- **Shape:** modular monolith with `api`, `services`, `models`, `schemas`, and `core` boundaries. Keep domain modules in this deployable until scale or ownership justifies separation.
- **Persistence:** PostgreSQL 16 + pgvector. Relational rows remain authoritative; vectors are derived and tagged with model name. `document_versions` supports version history in the schema, while the current upload path creates only version 1 and `documents.sha256_hash` enforces byte-level deduplication.
- **Embedding dimension:** the ORM and initial SQL migration currently fix vectors at 1536 dimensions. `EMBEDDING_DIMENSIONS` configures the provider/request validation, but changing it alone does not change the database column or ORM type; keep it at 1536 unless a coordinated migration and re-embedding are done. The initial migration creates partial HNSW indexes for chunk and PYQ vectors; measure write/storage/search trade-offs before production tuning.
- **File storage:** content-addressed local volume in development, addressed by SHA-256; replaceable by object storage. The database stores key, MIME type, size and hash, not large blobs.
- **Ingestion:** upload creates a `pending` document, version 1, processing job, and outbox row in one PostgreSQL transaction. An API-lifespan dispatcher periodically publishes outbox rows to Redis/RQ, retries Redis errors with backoff, and rechecks pending or stale processing jobs; the migration adopts pre-existing pending jobs. Stable RQ IDs and a PostgreSQL advisory lock prevent duplicate concurrent execution of the same job, while chunks and extracted PYQ questions use database uniqueness for idempotent replays. Uploads serialize by content hash, and a newly created permanent file is removed after a failed DB transaction only when no committed document references it. Existing-file duplicate handling remains intact. Run `alembic upgrade head` on existing databases to install the outbox and PYQ uniqueness constraint. The current upload endpoint rejects identical file hashes and does not provide a changed-file version upload flow; changed content currently creates a separate document.
- **Security:** JWT user context is authoritative; per-request permitted-document filters are applied inside chunk/question retrieval. User filters only narrow that set. Upload and verification require admin roles. Department-admin writes to timetable, calendar, and campus information are restricted to their own department; referenced source documents are scope-checked. Access-token refresh rotates the active session with a conditional one-time revoke to prevent concurrent reuse. Revoked-session state is stored in PostgreSQL `auth_sessions`; the supplied security design mentions a Redis blocklist, so this is an implementation deviation (Redis currently backs RQ).
- **Notices:** extraction is unverified by default. `notice_actions.deadline_verified` gates calendar projection. Revision chains use `supersedes_id`; cycles are rejected, and approving a revision deactivates prior notices and their calendar events. Re-importing notice actions invalidates prior event verification before replacing action rows.
- **Timetable/calendar/campus:** absent from the supplied design schema and API doc, but explicitly requested in your task. Add normalized `timetable_entries`, `calendar_events`, and `campus_information` with provenance and visibility metadata.
- **API:** `/api/v1`, JSON responses include `request_id`; uploads are multipart. Errors use `{code,message,details,request_id}`. `/search` returns retrieval results; `/curriculum/query` can call a basic optional evidence-grounded provider adapter and restricts citation IDs to retrieved chunks, or abstains when generation is unavailable. This is integration plumbing, not the team's completed query-understanding/RAG product work.
- **Response correlation:** health responses use the middleware request ID, matching the `X-Request-ID` response header. Success payloads remain endpoint-specific; errors use the common error envelope.
- **README contract differences:** the supplied README's `/admin/documents/ingest` route is not implemented; upload is available at `/admin/documents/upload` (and `/admin/documents`). Its sample `processing.curriculum.pipeline` command is also absent; use document upload plus the RQ worker.
- **Implementation boundary:** the worker handles digital PDF/text extraction, initial structural chunking, optional OpenAI-compatible embeddings, and basic notice/PYQ extraction. The provider adapter also exposes basic grounded answer generation for integration. Scanned-PDF OCR, robust curriculum table parsing and SQL-vs-vector intent routing, automated notice revision similarity/diff, full RAG/query understanding, structured access logging, frontend, and production evaluation are not complete here; RAG and frontend ownership remains with the assigned teammates.

## Proposed core schema and relationships

```mermaid
erDiagram
  USERS ||--o{ DOCUMENTS : uploads
  DOCUMENTS ||--o{ DOCUMENT_VERSIONS : has
  DOCUMENTS ||--o{ PROCESSING_JOBS : processes
  DOCUMENT_VERSIONS ||--o{ CHUNKS : extracts
  DOCUMENTS ||--o{ CURRICULUM_COURSES : sources
  CURRICULUM_COURSES ||--o{ COURSE_PREREQUISITES : has
  DOCUMENTS ||--o| NOTICES : describes
  NOTICES ||--o{ NOTICE_ACTIONS : yields
  NOTICES }o--o| NOTICES : supersedes
  DOCUMENTS ||--o| PYQ_PAPERS : describes
  PYQ_PAPERS ||--o{ PYQ_QUESTIONS : contains
  DOCUMENTS ||--o{ AUDIT_LOG : provenance
  USERS ||--o{ AUDIT_LOG : performs
```

| Entity | Key fields and constraints |
|---|---|
| `users` | UUID, unique email, password hash, role enum, department/regulation, active state. |
| `documents` | UUID, unique SHA-256, document type/status, filename/MIME/size/storage key, uploader, JSONB roles/departments, timestamps. |
| `document_versions` | Document FK, monotonic version number unique per document, hash, parser version, creation time, metadata. The current upload creates version 1; identical file bytes return a duplicate conflict, and changed-file version upload is not implemented. |
| `processing_jobs` | Document/version FK, stage/status, attempts, error code/message, started/finished timestamps. Preserve failures for inspection/retry. |
| `chunks` | Version FK, ordinal, structural type, content, 1-indexed page, section, JSONB filters, embedding model, nullable `vector(1536)`. Unique `(version_id, ordinal)`. |
| `curriculum_courses` | Source document FK, course code/name, L-T-P-C, course type, semester, department/regulation, elective group, raw prerequisite text, source page. Unique identity `(course_code, regulation_year, department_code, document_id)` to retain source versions. |
| `course_prerequisites` | Course FK, raw prerequisite code and optional resolved course FK. |
| `notices` | Unique document FK, title/authority/dates/audience, active/verified state, optional prior notice FK. |
| `notice_actions` | Notice FK, description, deadline, verification actor/time. |
| `pyq_papers` | Unique document FK, subject/branch/year/exam/semester metadata. |
| `pyq_questions` | Paper FK, parent question FK, number/subquestion/text/marks/OR flag, topic/unit, page + bounding box, nullable embedding/model metadata. |
| `timetable_entries` | Course/label, cohort scope, weekday, local start/end time, term dates, room, timezone, source document, visibility. Validate end after start and weekday range. |
| `calendar_events` | Title/description, start/end with timezone, event type, audience scope, source notice/action or document, verification flag. Unverified notice actions are not promoted. |
| `campus_information` | Category, key, title/content, structured JSON, source document, visibility, validity interval, updated timestamp. |
| `audit_log` | Actor, action, entity, JSON context, request ID/IP, timestamp. Append-only by application policy. |

The supplied schema uses separate curriculum/notice chunk tables and puts a vector directly on each PYQ question. This proposal uses one versioned `chunks` store with typed domain metadata; question embeddings remain on questions because their retrieval unit and source location differ. This reduces duplicated retrieval code while preserving per-domain provenance. Typed calendar and campus tables are additions to fulfill your request.

## Core API contracts (all routes under `/api/v1`)

Common error: `4xx/5xx {"code":"...","message":"...","details":{},"request_id":"uuid"}`. JSON responses include a request ID. Authenticated routes derive scope from JWT. Pagination is implemented on document and curriculum-course lists, notices, and audit-log; timetable, calendar, campus-information, and PYQ-paper lists currently return their available records without pagination.

| Method and route | Contract |
|---|---|
| `POST /admin/documents` or `/admin/documents/upload` | Admin multipart `file`, `doc_type`, optional metadata/permissions. `202 {document_id,version_id,status:"pending",status_url,request_id}`. Duplicate bytes return `409 DUPLICATE_DOCUMENT` with existing ID. The README's proposed `/admin/documents/ingest` alias is absent. |
| `GET /admin/documents/{id}` | Admin status/detail including hash, latest processing stage, attempts, and recorded error code/message. |
| `GET /admin/documents` | Admin filtered/paginated document list. |
| `POST /admin/documents/{id}/retry`, `PATCH /admin/documents/{id}/status` | Admin retries failed ingestion or records an allowed processing status update. |
| `POST /admin/documents/{id}/chunks` | Admin payload `{version_id,chunks:[{ordinal,content,chunk_type,page_number,section,metadata,embedding?,embedding_model?}]}`; validates vector dimensions and upserts by version/ordinal. |
| `POST /admin/documents/{id}/curriculum/courses` | Admin imports typed course records and prerequisite codes from a curriculum source document. |
| `POST /admin/documents/{id}/pyq/paper` | Admin imports paper metadata and question records, including marks and source-page fields. |
| `POST /admin/documents/{id}/notice` | Admin imports notice metadata and extracted actions from a source document. |
| `POST /search` | Authenticated `{query,module:"curriculum|notice|pyq|auto",filters,query_embedding?,limit}`. Applies role/department scope before retrieval. Returns `{results:[{chunk_id,content,chunk_type,page_number,section,metadata,document_id,document_name,version_number,score}],request_id}`. |
| `POST /curriculum/query` | `{query,regulation_year?,department_code?,semester?}`. Returns `{answer,abstained,abstention_reason,citations,confidence,request_id}`. The current optional provider adapter may generate an answer from retrieved evidence; without a provider or matching evidence, it returns an explicit abstention and citations where available. |
| `GET /curriculum/courses`, `GET /curriculum/courses/{code}` | Structured filtering by regulation, department, semester, type; source page/document in result. |
| `POST /pyq/search` | `{query,subject_code?,academic_year_from?,academic_year_to?,exam_type?,marks_min?,branches?}`. Returns matched questions with marks/topic/unit, source document/page/bbox and score. |
| `GET /pyq/papers`, `GET /pyq/questions/{id}` | Structured paper listing and full question/source lookup. |
| `GET /notices`, `GET /notices/{id}`, `GET /notices/{id}/history` | Active, audience-scoped feed; details include only verified actions for user-facing calendar projection; history admin-only. |
| `POST /notices/query` | Authenticated notice-specific search using the shared query request shape; results are audience and document-permission scoped. |
| `POST /admin/notices/{id}/verify` | Admin `{action:"approve|reject",corrections?,verified_action_ids?}`. Append audit entry; approval activates notice and only selected actions. |
| `GET /timetable` | Authenticated filters `department_code`, `cohort`, `term_date`; returns `{entries,total,request_id}` scoped to the user. |
| `GET /calendar/events` | Authenticated required date range `from_date`, `to_date`; returns `{events,total,request_id}` and excludes unverified events. |
| `POST /admin/timetable`, `POST /admin/calendar/events`, `PATCH /admin/calendar/events/{id}/verify` | Admin creates schedule/event records; new calendar events remain unverified until an admin verifies them. |
| `GET /campus/info`, `GET /campus/info/{key}` | Public or authenticated static records by category/key; list returns `{items,total,request_id}` and details include validity window. |
| `PUT /admin/campus/info/{key}` | Admin creates or updates a campus-information record and its visibility/validity metadata. |
| `GET /admin/audit-log` | Platform-admin paginated filters; audit records are immutable through API. |

## Implementation status

- Implemented: FastAPI app and config, SQL initial migration, JWT session creation/one-time access-token refresh rotation/revocation, strict JWT claim/header validation, role checks, admin user provisioning, SHA-256 upload/dedup with rollback cleanup for newly created files, bounded streaming upload staging and supported-file validation, exact-job RQ enqueue/retry with PostgreSQL advisory locking and idempotent chunk/PYQ writes, processing status/error tracking, PDF/text extraction, structural page/heading chunks, optional embedding and basic grounded-generation provider calls with response validation, scoped full-text/vector retrieval, curriculum/PYQ import and query APIs, notice import/version/verification, verified deadline calendar projection, department-scoped timetable/calendar/campus writes with audit entries, sample data and smoke script. The current vector schema is fixed at 1536 dimensions and startup rejects a conflicting setting; the JWT key must be a unique value of at least 32 characters. Login supports legacy `@campus.local` records as well as regular email addresses. The simple provider integration is not a claim that the separately assigned RAG work is complete.
- Known gaps: OCR for scanned PDFs; robust course-table/prerequisite and advanced PYQ subquestion/bounding-box extraction; changed-file version uploads; automated notice revision similarity/diff; curriculum natural-language intent routing between structured SQL and semantic retrieval; login rate limiting; external institutional SSO and separate refresh tokens; object storage and malware scanning; retrieval confidence thresholds/conflict handling; claim-level answer verification; extensive integration/evaluation coverage; additional provider adapters. Embeddings/generation require an OpenAI-compatible endpoint and key. Without a key, lexical retrieval works and generated curriculum answers abstain with retrieved citations when available.
- Evaluation status: the supplied evaluation document defines targets, including a 50+ item curriculum benchmark, but no benchmark dataset/results were found in this workspace during the alignment review. Do not report those targets as met until measured.

## Incremental delivery order

1. Complete and run the local setup; initialize the DB and Redis, seed sample records, and run the smoke script.
2. Add OCR and stronger structural curriculum/PYQ extraction, then validate against the supplied evaluation targets.
3. Add benchmark/evaluation coverage and deployment hardening (secret management, migration role workflow, production storage).

Team handoff: this file is the shareable architecture/schema/API contract. Metadata interchange is the `documents` + `document_versions` shape; chunk handoff is the `chunks` payload above; retrieval consumers use `/search`, while answer/evidence consumers use `/curriculum/query`. JSON response objects carry `request_id`.
