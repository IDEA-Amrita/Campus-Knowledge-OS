# Security and Access Control

> **Document Status:** Design Specification — implementation is a Phase 2 deliverable (after Phase 1 prototype establishes the retrieval foundation).

---

## Table of Contents

- [Threat Model](#threat-model)
- [Authentication](#authentication)
- [Role-Based Access Control](#role-based-access-control)
- [Document-Level Permissions](#document-level-permissions)
- [Retrieval Scoping](#retrieval-scoping)
- [Source Authority and Data Governance](#source-authority-and-data-governance)
- [Responsible AI Constraints](#responsible-ai-constraints)
- [Operational Security](#operational-security)
- [Audit and Accountability](#audit-and-accountability)

---

## Threat Model

The primary threats Campus Knowledge OS must guard against are:

| Threat | Description | Control |
|---|---|---|
| Unauthorised information access | A student from one department accessing another department's restricted curriculum or notices | RBAC + document-level permissions + retrieval scoping |
| Privilege escalation | A user obtaining capabilities beyond their assigned role | Server-side role validation on every request |
| LLM grounding bypass | The LLM producing answers from its parametric memory rather than retrieved evidence | Prompt constraints + abstention evaluation |
| Notice data manipulation | Unauthorised modification or ingestion of institutional documents | Document upload restricted to `department_admin` and above |
| Fabricated citations | The LLM hallucinating source references | Citation validation against retrieved chunk set before response |
| Prompt injection | Malicious content in user queries attempting to alter system behaviour | Input sanitisation + system prompt isolation |

Out of scope (institutional infrastructure):
- Network-level security (firewall, TLS) — handled by the deployment environment.
- Identity provider integration — planned as a future enhancement.
- Student record system access — explicitly excluded from the data model.

---

## Authentication

### JWT Token Structure

Access tokens are signed JWTs with the following claims:

```json
{
  "sub": "user-uuid",
  "role": "student",
  "department_code": "CSE",
  "regulation_year": "2021",
  "permitted_document_ids": null,
  "exp": 1234567890,
  "iat": 1234567890,
  "jti": "token-uuid"
}
```

`permitted_document_ids` is `null` for most roles (meaning the document-level permission check runs at request time against the database). For tightly restricted scenarios, specific document IDs can be encoded at token issuance.

### Token Lifecycle

| Event | Action |
|---|---|
| Login | Issue access token (60-minute expiry) |
| Token expiry | Client must call `/auth/refresh` |
| Logout | Token invalidation via server-side blocklist in Redis |
| Account deactivation | All active tokens are invalidated |

Tokens are validated on every API request by the authentication middleware. Invalid or expired tokens return `401 Unauthorized` with no body content (to avoid leaking information through error messages).

---

## Role-Based Access Control

Four roles are defined. Roles are assigned at account creation and are not user-modifiable.

| Role | Description |
|---|---|
| `student` | Can query curriculum, notices, and PYQs within their authorised scope |
| `faculty` | Same query access as `student`, with broader notice audience scope |
| `department_admin` | Can upload documents, verify notices, and access department audit data |
| `platform_admin` | Full platform access including cross-department data and full audit log |

RBAC is enforced at the route level via a FastAPI dependency that reads the role from the validated JWT claims. Attempting to access a `department_admin` endpoint with a `student` token returns `403 Forbidden`.

---

## Document-Level Permissions

Each document record carries:

```sql
permitted_roles         JSONB  -- ["student", "faculty", "department_admin", "platform_admin"]
permitted_departments   JSONB  -- ["CSE", "IT"] or null (all departments)
```

Before any chunk retrieval is performed, the system resolves:

```
permitted_document_ids = SELECT id FROM documents
    WHERE permitted_roles @> ARRAY[user.role]::jsonb
    AND (permitted_departments IS NULL
         OR permitted_departments @> to_jsonb(user.department_code))
```

This set of `permitted_document_ids` is passed as a mandatory pre-filter on every pgvector query. A chunk from a document outside this set is never retrieved, regardless of semantic similarity.

---

## Retrieval Scoping

The access control flow for a query:

```
1. Validate JWT → extract user context
2. Resolve permitted_document_ids (SQL query against documents table)
3. Apply user-supplied filters (narrow scope, never expand)
4. Execute pgvector ANN search with:
      WHERE document_id = ANY(permitted_document_ids)
      AND [user-supplied metadata filters]
5. Return chunks → pass to grounded generation
```

The key security invariant: **step 4 always applies the `document_id` filter as a mandatory WHERE clause.** The LLM receives only the chunks that survived this filter. It has no mechanism to access or reference content from documents outside the user's authorised scope.

---

## Source Authority and Data Governance

### Approved Sources Only

The ingestion pipeline accepts only documents uploaded by authenticated `department_admin` or `platform_admin` users. There is no mechanism for:

- Automated scraping of institutional portals or external web pages.
- Ingestion of documents submitted by `student` or `faculty` role users.
- Ingestion of private student academic records, grades, or personal data.

All documents in the system are explicitly institutional documents (curriculum handbooks, official notices, question paper archives) deposited by authorised staff.

### No Confidential Student Data

The platform does not ingest, store, or process:
- Student grades or academic performance records.
- Student personal details beyond what is provided at account registration (email, department, regulation year).
- Results of student interactions beyond what is necessary for session management.

---

## Responsible AI Constraints

### LLM Grounding

The LLM component receives a system prompt that explicitly constrains its behaviour:

```
You are a university information assistant. You answer questions using ONLY
the evidence provided below. Do not use any knowledge from your training data
to answer factual questions about courses, deadlines, or regulations.

If the provided evidence does not contain sufficient information to answer the
question, you must respond with an explicit abstention stating what information
is unavailable and why you cannot answer.

For every factual claim, you must cite the specific document, section, and
page from the evidence below that supports it.
```

This prompt is not user-modifiable and is applied server-side before every generation request.

### Citation Validation

After the LLM produces a candidate answer, the backend validates each citation:

1. The cited `document_id` must be in the evidence set provided to the LLM.
2. The cited page number must correspond to the page from which the chunk was retrieved.
3. The cited excerpt must appear in the chunk text.

If any citation fails validation, the response is marked with `confidence: low` and the citation is flagged as unverified.

### Abstention Triggers

The generation pipeline enforces abstention when:

- The retrieved evidence set is empty after all filters are applied.
- All retrieved chunks have a similarity score below a configured minimum threshold.
- The user's query is classified as outside the platform's scope (e.g., asking for student grade information).
- Two retrieved sources from the same notice family contain contradictory information (pending administrative resolution).

---

## Operational Security

### Environment Variables

No credentials, API keys, or secrets are committed to version control. All sensitive configuration is provided via environment variables from `.env` (local) or a secrets manager (production, planned).

### Database Access

The FastAPI backend connects to PostgreSQL using a least-privilege application user with `SELECT`, `INSERT`, and `UPDATE` permissions on application tables. `DROP`, `CREATE`, and `ALTER` are reserved for the migration user.

### Input Sanitisation

All user-supplied query text is treated as untrusted input:
- Parameterised queries are used for all database operations (via SQLAlchemy).
- User query text is passed to the LLM as data, not as part of the system prompt.
- No user-supplied content is interpolated into SQL strings.

---

## Audit and Accountability

The `audit_log` table records every significant event:

| Event Type | Logged Information |
|---|---|
| `auth.login` | User ID, timestamp, IP address |
| `auth.logout` | User ID, timestamp |
| `document.uploaded` | User ID, document ID, filename |
| `document.ingested` | Document ID, status, ingestion duration |
| `document.discarded` | Document ID, reason (duplicate / rejected) |
| `notice.verified` | Notice ID, admin user ID, action taken, corrections made |
| `query.executed` | User ID (hashed), module, filters applied, document IDs accessed, abstention flag |

Audit log entries are write-once. No application code path deletes or modifies audit records. The audit log is accessible only to `platform_admin` users.
