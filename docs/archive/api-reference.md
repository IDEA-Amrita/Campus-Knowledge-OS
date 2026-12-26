# API Reference

> **Document Status:** Route and contract reference, checked against the current FastAPI code. The FastAPI routes and `/openapi.json` are authoritative if a response shape changes. Some older examples below may lag the implementation.
>
> All application endpoints are under `/api/v1/`, except the public `/health` endpoint. Response fields vary by endpoint.

---

## Overview

| Property | Value |
|---|---|
| Base URL (development) | `http://localhost:8001/api/v1` |
| Base URL (shared deployment) | Use the deployed API domain followed by `/api/v1` |
| Authentication | Bearer JWT in `Authorization` header. Search, questions, curriculum, notices, papers and calendar also work without one, limited to public material |
| Content Type | `application/json` |
| API versioning | URL path: `/api/v1/` |

### Common response behavior

Many success and error responses include `request_id`; there is no guaranteed common `timestamp` field. Check the endpoint response itself for its fields.

### Standard Error Schema

```json
{
  "code": "CURRICULUM_NOT_FOUND",
  "message": "No curriculum document found for CSE / 2021 regulation",
  "details": {},
  "request_id": "uuid"
}
```

---

## Authentication Endpoints

### POST `/auth/login`

Authenticate with email and password. Returns a JWT access token.

**Request:**
```json
{
  "email": "student@university.edu",
  "password": "..."
}
```

**Response `200`:**
```json
{
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": {
    "id": "uuid",
    "role": "student",
    "department_code": "CSE",
    "regulation_year": "2021"
  },
  "request_id": "uuid"
}
```

**Response `401`:**
```json
{
  "code": "INVALID_CREDENTIALS",
  "message": "Invalid email or password",
  "request_id": "uuid"
}
```

### POST `/auth/refresh`

Send the current valid bearer access token in `Authorization`; no request body is required. The backend revokes that session token and returns a replacement:

```json
{
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 3600,
  "request_id": "uuid"
}
```

Refresh is a rotation operation, so concurrent attempts using the same token race and only one can succeed. The frontend attempts refresh shortly before expiry. An expired or revoked token cannot be refreshed and requires signing in again.

### POST `/auth/logout`

Send a valid bearer token with no body. Returns `{"message":"Session revoked","request_id":"uuid"}`.

---

## Curriculum Endpoints

### POST `/curriculum/query`

Natural language query over curriculum content.

**Request:**
```json
{
  "query": "What are the prerequisites for Advanced Algorithms?",
  "regulation_year": "2021",
  "department_code": "CSE",
  "semester": null
}
```

**Response `200`:**
```json
{
  "answer": "Advanced Algorithms (21CS601) requires...",
  "abstained": false,
  "abstention_reason": null,
  "citations": [
    {
      "document_id": "uuid",
      "document_name": "CSE-2021-Curriculum.pdf",
      "page": 47,
      "section": "Semester VI Prerequisites",
      "excerpt": "21CS601 — Advanced Algorithms: Prerequisite: 21CS401"
    }
  ],
  "confidence": "high",
  "request_id": "uuid"
}
```

**Abstention response `200`:**
```json
{
  "answer": null,
  "abstained": true,
  "abstention_reason": "No curriculum document is available for ECE / 2019 regulation in the current authorised document set.",
  "citations": [],
  "confidence": null,
  "request_id": "uuid"
}
```

### GET `/curriculum/courses`

List courses with optional filters.

**Query parameters:** `regulation_year`, `department_code`, `semester`, `course_type` (`core` / `PE` / `NPE`), `page`, `limit`

**Response `200`:**
```json
{
  "courses": [
    {
      "id": "uuid",
      "course_code": "21CS601",
      "course_name": "Advanced Algorithms",
      "lecture_hours": 3,
      "tutorial_hours": 0,
      "practical_hours": 0,
      "credits": 3,
      "course_type": "core",
      "semester": 6,
      "regulation_year": "2021",
      "department_code": "CSE"
    }
  ],
  "total": 142,
  "page": 1,
  "limit": 20
}
```

### GET `/curriculum/courses/{code}`

Retrieve a specific course record.

### GET `/curriculum/electives`

List elective groups.

**Query parameters:** `regulation_year`, `department_code`, `semester`, `group_type` (`PE` / `NPE`)

---

## Notice Endpoints

### GET `/notices`

List active notices filtered by the authenticated user's scope.

**Query parameters:** `page`, `limit`, `from_date`, `to_date`

**Response `200`:**
```json
{
  "notices": [
    {
      "id": "uuid",
      "title": "End Semester Examination Schedule — November 2024",
      "issuing_authority": "Controller of Examinations",
      "issue_date": "2024-11-01",
      "effective_date": "2024-11-15",
      "has_verified_deadlines": true
    }
  ],
  "total": 8
}
```

### GET `/notices/{id}`

Retrieve a full notice with verified action items.

### GET `/notices/{id}/history`

Retrieve the full version chain for a notice. Administrator only.

### POST `/notices/query`

Natural language search over notice content.

---

## PYQ Endpoints

### POST `/pyq/search`

Semantic topic-based question retrieval.

**Request:**
```json
{
  "query": "questions on memory management and paging",
  "subject_code": "21CS504",
  "academic_year_from": 2021,
  "academic_year_to": 2024,
  "exam_type": "end_semester",
  "marks_min": null,
  "branches": ["CSE", "IT"]
}
```

**Response `200`:**
```json
{
  "questions": [
    {
      "id": "uuid",
      "question_text": "Explain the working of the buddy system for memory allocation. [10M]",
      "marks": 10,
      "subject_code": "21CS504",
      "branch": "CSE",
      "academic_year": 2023,
      "exam_type": "end_semester",
      "unit_number": 3,
      "topic_tag": "Memory Management",
      "source_reference": {
        "document_id": "uuid",
        "document_name": "CSE-OS-End-Sem-2023.pdf",
        "page": 2,
        "bbox": {"x0": 72.0, "y0": 310.0, "x1": 540.0, "y1": 380.0}
      },
      "similarity_score": 0.91
    }
  ],
  "total_retrieved": 14,
  "request_id": "uuid"
}
```

### GET `/pyq/papers`

List available question papers. Filters: `branch`, `subject_code`, `academic_year`, `exam_type`.

### GET `/pyq/questions/{id}`

Retrieve a single question with full metadata and source reference.

---

## Timetable, Calendar, and Campus Information

These routes are implemented in the current backend. JSON examples are omitted where the endpoint only uses query parameters.

### GET `/timetable`

The token is optional. Visitors see only published class timetables and must pass `department_code` or `cohort`; without either, the list is empty. Signed-in users also see entries within their role and department.

Optional query parameters: `department_code`, `cohort`, `semester` (1–12), and `term_date` (`YYYY-MM-DD`). Each entry has a `source_url` when it came from a published file. Returns `{"entries": [...], "total": number, "request_id": "uuid"}`.

### GET `/timetable/classes`

The token is optional. Lists classes that have a timetable the reader may see. Returns `{"classes": [{"department_code": "CSE", "cohort": "BTech CSE A", "semester": 6}], "request_id": "uuid"}`.

### POST `/admin/timetable`

Requires an administrator bearer token. JSON body requires `title`, `weekday` (0–6, Sunday is 0), `starts_at` and `ends_at` (local time strings). Optional fields include `course_code`, `department_code`, `cohort`, `semester`, `timezone`, `room`, `term_start`, `term_end`, `document_id`, and `visibility`. Returns the new entry `id` and `request_id`.

### GET `/calendar/events`

Requires a bearer token. Required query parameters: `from_date` and `to_date` (`YYYY-MM-DD`, inclusive). Returns `{"events": [...], "total": number, "request_id": "uuid"}`. The server interprets the date range in `Asia/Kolkata` when filtering timestamped events.

### POST `/admin/calendar/events`

Requires an administrator bearer token. JSON body requires `title`, `event_type`, and timezone-qualified `starts_at`; `ends_at` is optional. Optional fields include `description`, `timezone`, `audience_scope`, `document_id`, `notice_id`, and `notice_action_id`. Newly created events are unverified. Returns `id`, `verified`, and `request_id`.

### PATCH `/admin/calendar/events/{event_id}/verify`

Requires an administrator bearer token. Pass required query parameter `verified=true|false`; no JSON body. Returns `id`, `verified`, and `request_id`.

### GET `/campus/info`

Optional bearer token. Optional query parameter: `category`. Returns `{"items": [...], "total": number, "request_id": "uuid"}` with visibility filtering applied.

### GET `/campus/info/{key}`

Optional bearer token. Returns one visible item with `category`, `info_key`, `title`, `content`, `data`, validity dates, and `updated_at`; otherwise returns `404`.

### PUT `/admin/campus/info/{key}`

Requires an administrator bearer token. JSON body requires `category` and `title`; optional fields include `content`, `data`, `document_id`, `visibility`, `valid_from`, and `valid_until`. Returns `key`, `status: "saved"`, and `request_id`.

---

## Administration Endpoints

All administration endpoints require `role: department_admin` or `role: platform_admin`.

### POST `/admin/documents/upload`

Upload a document for ingestion. Returns the document ID and status polling URL.

**Response `202`:**
```json
{
  "document_id": "uuid",
  "status": "pending",
  "status_url": "/api/v1/admin/documents/uuid"
}
```

### GET `/admin/documents/{id}`

Poll document ingestion status.

Document status values are `pending`, `processing`, `text_extracted`, `indexed`, `failed`, or `discarded`. `text_extracted` means text and chunks were stored, but semantic embeddings are missing or incomplete; lexical search can still return the content. The response includes `error_code: "EMBEDDING_FAILED"` and an error message, and administrators can retry the document.

### GET `/admin/documents`

List all documents with status. Supports filters: `doc_type`, `status`.

### POST `/admin/notices/{id}/verify`

Confirm or reject a notice pending administrator verification.

**Request:**
```json
{
  "action": "approve",
  "corrections": {
    "effective_date": "2024-11-20"
  },
  "verified_action_ids": ["uuid1", "uuid2"]
}
```

### Institutional sources

These routes need a platform administrator.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/admin/sources` | Each source with its status, last error, and item counts by category and state. `automatic` names the categories imported on every sync |
| `PATCH` | `/admin/sources/{key}` | Body: `enabled`, `interval_hours` (1–720) |
| `POST` | `/admin/sources/{key}/sync` | Start a sync. Returns `202`, or `409 SYNC_RUNNING` |
| `GET` | `/admin/sources/{key}/items` | Listed documents. Filters: `category`, `doc_type`, `state`, `page`, `limit` (up to 200) |
| `POST` | `/admin/sources/{key}/import` | Body: `category`. Imports everything in it; curricula without a department and year are skipped. `409 NOTHING_TO_IMPORT` when none are ready |
| `POST` | `/admin/sources/items/{item_id}/import` | Import one item. A curriculum needs `department_code` and `regulation_year` in the body |

### GET `/admin/audit-log`

Query the audit log. Filters: `user_id`, `action`, `entity_type`, `from`, `to`. Platform admin only.
