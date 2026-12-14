# API Reference

> **Document Status:** Proposed API design — not yet implemented.
>
> This document describes the planned REST API for Campus Knowledge OS. All endpoints are under `/api/v1/`. Endpoints marked **[proposed]** do not exist yet.

---

## Overview

| Property | Value |
|---|---|
| Base URL (development) | `http://localhost:8000/api/v1` |
| Base URL (production) | To be determined |
| Authentication | Bearer JWT in `Authorization` header |
| Content Type | `application/json` |
| API versioning | URL path: `/api/v1/` |

### Common Response Fields

Every response includes:

```json
{
  "request_id": "uuid",
  "timestamp": "ISO 8601"
}
```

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

### POST `/auth/login` [proposed]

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

### POST `/auth/refresh` [proposed]

Exchange a valid access token for a new one.

### POST `/auth/logout` [proposed]

Invalidate the current session.

---

## Curriculum Endpoints

### POST `/curriculum/query` [proposed]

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

### GET `/curriculum/courses` [proposed]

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

### GET `/curriculum/courses/{code}` [proposed]

Retrieve a specific course record.

### GET `/curriculum/electives` [proposed]

List elective groups.

**Query parameters:** `regulation_year`, `department_code`, `semester`, `group_type` (`PE` / `NPE`)

---

## Notice Endpoints

### GET `/notices` [proposed]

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

### GET `/notices/{id}` [proposed]

Retrieve a full notice with verified action items.

### GET `/notices/{id}/history` [proposed]

Retrieve the full version chain for a notice. Administrator only.

### POST `/notices/query` [proposed]

Natural language search over notice content.

---

## PYQ Endpoints

### POST `/pyq/search` [proposed]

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

### GET `/pyq/papers` [proposed]

List available question papers. Filters: `branch`, `subject_code`, `academic_year`, `exam_type`.

### GET `/pyq/questions/{id}` [proposed]

Retrieve a single question with full metadata and source reference.

---

## Administration Endpoints

All administration endpoints require `role: department_admin` or `role: platform_admin`.

### POST `/admin/documents/upload` [proposed]

Upload a document for ingestion. Returns the document ID and status polling URL.

**Response `202`:**
```json
{
  "document_id": "uuid",
  "status": "pending",
  "status_url": "/api/v1/admin/documents/uuid"
}
```

### GET `/admin/documents/{id}` [proposed]

Poll document ingestion status.

Document status values are `pending`, `processing`, `text_extracted`, `indexed`, `failed`, or `discarded`. `text_extracted` means text and chunks were stored, but semantic embeddings are missing or incomplete; lexical search can still return the content. The response includes `error_code: "EMBEDDING_FAILED"` and an error message, and administrators can retry the document.

### GET `/admin/documents` [proposed]

List all documents with status. Supports filters: `doc_type`, `status`.

### POST `/admin/notices/{id}/verify` [proposed]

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

### GET `/admin/audit-log` [proposed]

Query the audit log. Filters: `user_id`, `action`, `entity_type`, `from`, `to`. Platform admin only.
