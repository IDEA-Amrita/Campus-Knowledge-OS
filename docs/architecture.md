# Architecture Overview

> **Document Status:** Design Specification — implementation has not yet started.
>
> This document describes the proposed architecture for Campus Knowledge OS. It is a living specification that will be updated as implementation decisions are confirmed.

---

## Table of Contents

- [Architectural Principles](#architectural-principles)
- [System Decomposition](#system-decomposition)
- [Component Descriptions](#component-descriptions)
- [Data Flow Contracts](#data-flow-contracts)
- [Concurrency and Background Processing](#concurrency-and-background-processing)
- [Configuration and Environment](#configuration-and-environment)
- [Observability](#observability)

---

## Architectural Principles

Campus Knowledge OS is designed as a **modular monolith**: a single deployable backend service structured into well-separated internal modules rather than independent microservices. This decision reflects the team's size (five members), the development timeline, and the absence of independent scaling requirements across modules at this stage.

| Principle | Consequence |
|---|---|
| Evidence-grounded answers | LLM receives only retrieved, authorised evidence; never acts as an authority on institutional facts |
| Access control at the data layer | Permissions are enforced before vector retrieval executes, not after |
| Explicit abstention | The system is evaluated on its ability to refuse confidently when evidence is absent |
| Structural-aware chunking | Chunks respect document structure; fixed-token boundaries are explicitly avoided |
| Single persistence store | PostgreSQL with pgvector extension handles both structured records and vector search |

---

## System Decomposition

```mermaid
graph TD
    subgraph Presentation["Presentation Layer"]
        NEXT["Next.js 14 App Router\nTypeScript SSR/CSR"]
    end

    subgraph API["API Layer — FastAPI"]
        AUTH_MW["Auth Middleware\nJWT validation · RBAC scope resolution"]
        ROUTER["API Router\n/v1/curriculum · /v1/notices · /v1/pyq\n/v1/chat · /v1/admin · /v1/auth"]
    end

    subgraph Services["Service Layer"]
        CUR_SVC["Curriculum Service\nRetrieval · RAG · Citation"]
        NOT_SVC["Notice Service\nFeed · Search · Version"]
        PYQ_SVC["PYQ Service\nSearch · Aggregation · Reference"]
        ADM_SVC["Admin Service\nIngestion trigger · Verification · Audit"]
    end

    subgraph Processing["Processing Layer"]
        ING["Ingestion Coordinator\nRoutes documents to domain parsers"]
        CUR_PROC["Curriculum Processor\nExtraction · Chunking · Tagging"]
        NOT_PROC["Notice Processor\nOCR · Metadata · Version detection"]
        PYQ_PROC["PYQ Processor\nBoundary detection · Tagging"]
        EMB["Embedding Service\nBatch embedding generation"]
    end

    subgraph Queue["Queue Layer"]
        REDIS["Redis"]
        RQ["RQ Workers\nAsync job processing"]
    end

    subgraph Data["Data Layer"]
        PG["PostgreSQL 16\nStructured records"]
        VEC["pgvector\nEmbedding vectors"]
    end

    subgraph External["External"]
        LLM["LLM API\nGrounded generation"]
        EMB_API["Embedding API\nVector generation"]
        DOCS["Authorised Document Sources"]
    end

    NEXT --> API
    API --> AUTH_MW --> ROUTER
    ROUTER --> CUR_SVC
    ROUTER --> NOT_SVC
    ROUTER --> PYQ_SVC
    ROUTER --> ADM_SVC
    CUR_SVC --> PG
    CUR_SVC --> VEC
    CUR_SVC --> LLM
    NOT_SVC --> PG
    NOT_SVC --> VEC
    NOT_SVC --> LLM
    PYQ_SVC --> PG
    PYQ_SVC --> VEC
    PYQ_SVC --> LLM
    ADM_SVC --> REDIS
    ADM_SVC --> PG
    REDIS --> RQ
    RQ --> ING
    ING --> CUR_PROC
    ING --> NOT_PROC
    ING --> PYQ_PROC
    CUR_PROC --> EMB
    NOT_PROC --> EMB
    PYQ_PROC --> EMB
    EMB --> EMB_API
    EMB --> VEC
    CUR_PROC --> PG
    NOT_PROC --> PG
    PYQ_PROC --> PG
    DOCS --> ING
```

---

## Component Descriptions

### Frontend (Next.js + TypeScript)

The web application uses Next.js App Router for server-side rendering of citation-rich response pages and client-side interactivity in the query interface.

Key architectural decisions:
- **Server Components** render the initial query response and citation panel (for SEO and performance).
- **Client Components** handle the interactive query input and streaming response updates.
- **API route handlers** are not used for data operations; all requests go to the FastAPI backend.

### Backend API (FastAPI)

A single FastAPI application exposing a versioned REST API under `/api/v1/`. All endpoints are async.

The middleware stack (innermost to outermost on request):
1. CORS policy enforcement.
2. Request ID generation (UUID injected into each request context).
3. Structured access logging.
4. JWT validation and user context binding.
5. RBAC scope resolution (permitted document IDs for the authenticated user).

### Ingestion Pipeline

Triggered by administrator upload or file system event. Runs as an RQ background job:

```
Document arrives
  → SHA-256 deduplication check
  → Document record created (status: PENDING)
  → Domain detection (curriculum / notice / pyq by folder path or metadata)
  → Domain-specific processor invoked
  → Processor emits: structured records + chunk objects
  → Embedding service generates vectors for all chunks
  → Chunk records + vectors persisted
  → Document status: INDEXED
  → Audit log entry written
```

### LLM Integration

The LLM is used exclusively for two operations:
1. **Grounded answer generation:** Given retrieved, authorised context chunks, produce a coherent natural-language answer with citations.
2. **Metadata extraction assistance:** In the notice processor, extract structured fields (dates, deadlines, target audience) from OCR text.

The LLM is never queried directly by users. All LLM calls go through the service layer, which enforces grounding constraints at the prompt level.

---

## Data Flow Contracts

### Query Request Contract

A query request from the frontend must include:

```json
{
  "query": "string — natural language question",
  "module": "curriculum | notice | pyq | auto",
  "filters": {
    "regulation_year": "optional string",
    "department_code": "optional string",
    "semester": "optional integer"
  }
}
```

The backend enforces:
- `filters` are intersected with the user's RBAC-permitted scope before retrieval.
- User-supplied `filters` can only narrow scope, never expand beyond RBAC limits.

### Evidence Response Contract

Every response from the retrieval and generation pipeline must include:

```json
{
  "answer": "string | null",
  "abstained": "boolean",
  "abstention_reason": "string | null",
  "citations": [
    {
      "document_id": "uuid",
      "document_name": "string",
      "page": "integer",
      "section": "string | null",
      "excerpt": "string"
    }
  ],
  "confidence": "high | medium | low",
  "request_id": "uuid"
}
```

A response with `abstained: true` will have `answer: null` and a human-readable `abstention_reason`.

---

## Concurrency and Background Processing

### RQ Job Queue

Document ingestion is decoupled from the HTTP request cycle. When an administrator uploads a document:

1. The API endpoint validates the upload, persists the file, and creates a document record with `status: PENDING`.
2. An ingestion job is enqueued in Redis.
3. The API returns a `202 Accepted` response with the document ID and a status polling endpoint.
4. An RQ worker picks up the job and processes the document asynchronously.
5. Status can be polled via `GET /api/v1/admin/documents/{id}`.

### Database Connection Pooling

FastAPI uses SQLAlchemy with an async engine and a configured connection pool. Embedding service calls and LLM API calls are both made asynchronously within the same request context.

---

## Configuration and Environment

All runtime configuration is managed through environment variables, loaded via Pydantic `BaseSettings`. No configuration is committed to source control.

| Variable | Purpose |
|---|---|
| `POSTGRES_URL` | Async PostgreSQL connection string |
| `REDIS_URL` | Redis connection URL |
| `LLM_PROVIDER` | `openai` / `gemini` / `ollama` |
| `LLM_API_KEY` | Provider API key |
| `EMBEDDING_MODEL` | Embedding model identifier |
| `EMBEDDING_DIMENSIONS` | Must match pgvector column dimension |
| `JWT_SECRET_KEY` | Signing key for JWT tokens |
| `JWT_ALGORITHM` | Default: `HS256` |
| `ALLOWED_ORIGINS` | CORS-permitted origins |

---

## Observability

Planned (not yet implemented):

- **Structured logging:** Every request logs request ID, user ID (hashed), endpoint, duration, and document IDs accessed.
- **Audit log:** All document access, ingestion events, and administrator actions are written to the `audit_log` table.
- **Metrics (future):** Prometheus metrics endpoint for request latency, retrieval timing, and embedding call latency.
