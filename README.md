<div align="center">

# Campus Knowledge OS

**Curriculum, Notice & PYQ Intelligence Platform**

*A document-centric academic knowledge engine that answers university queries from verified institutional sources — not from model memory.*

<br/>

[![Project Status](https://img.shields.io/badge/Status-Planning%20%2F%20Initial%20Development-blue?style=flat-square)](https://github.com/IDEA-Amrita/Campus-Knowledge-OS)
[![Phase](https://img.shields.io/badge/Current%20Phase-Curriculum%20Prototype-orange?style=flat-square)](#-development-roadmap)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Next.js](https://img.shields.io/badge/Next.js-14+-000000?style=flat-square&logo=nextdotjs&logoColor=white)](https://nextjs.org)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16+-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://postgresql.org)
[![pgvector](https://img.shields.io/badge/pgvector-0.7+-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://github.com/pgvector/pgvector)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white)](https://docker.com)
[![License](https://img.shields.io/badge/License-Pending-lightgrey?style=flat-square)](#-license)

<br/>

[Overview](#-project-overview) · [Problem](#-problem-statement) · [Solution](#-proposed-solution) · [Capabilities](#-product-capabilities) · [Architecture](#-system-architecture) · [Technical Deep Dive](#-technical-deep-dive) · [Database](#-database-design) · [Stack](#-technology-stack) · [Repo Structure](#-repository-structure) · [API](#-api-architecture) · [Evaluation](#-evaluation--quality-assurance) · [Roadmap](#-development-roadmap) · [Setup](#-local-development-setup) · [Team](#-team--project-credits)

</div>

---

## 01. Project Overview

Campus Knowledge OS is an authoritative, source-grounded university information and decision-support platform built for Amrita Vishwa Vidyapeetham. It addresses the fundamental unreliability of generic chatbots when applied to institutional knowledge: hallucinated deadlines, misquoted credit structures, missing regulation variants, and unverifiable answers.

The platform operates through three cooperating intelligence engines — **Curriculum Intelligence**, **Notice Intelligence**, and **PYQ Intelligence** — each built on a shared document ingestion and retrieval infrastructure backed by PostgreSQL and pgvector.

Every answer the system produces must be traceable to an authorised institutional document. The LLM component is deliberately constrained to synthesise and present retrieved evidence; it is never the primary authority on academic rules, official dates, or credit requirements.

**Who it serves:**

| Stakeholder | Primary Need |
|---|---|
| Students | Accurate course planning, deadline awareness, exam preparation |
| Faculty | Reliable syllabus verification, notice dissemination confirmation |
| Administrators | Verified notice publication, audit trails, role-based access |
| Departments | Regulation-aware curriculum queries, cross-branch PYQ aggregation |

**What distinguishes it from document search tools and generic RAG chatbots:**

- Domain-aware hierarchical chunking preserves the structural semantics of curriculum documents (semesters, L-T-P-C tables, PE/NPE groupings, prerequisites).
- Every answer cites the exact source document, section, and page. Citations are validated before the response is returned.
- Abstention is first-class: when retrieved evidence is absent, conflicting, or unauthorised for the requesting user, the system says so explicitly rather than fabricating an answer.
- Document-level access control is enforced before evidence is passed to the LLM, not after.
- Notice revisions are detected, versioned, and surfaced alongside the superseded document.
- PYQ questions are indexed at the individual question boundary — not at the PDF page level — allowing topic-based retrieval across branches and years.

---

## 02. Problem Statement

### 2.1 Opaque Curriculum Planning

University curriculum handbooks are authoritative but difficult to navigate. A single handbook PDF for one regulation year may span several hundred pages, covering multiple departments with varying credit structures, L-T-P-C allocations, professional electives, non-professional electives, prerequisite chains, and audit courses. Students planning their semesters, verifying prerequisites, or choosing electives must manually cross-reference multiple tables and sections. Different regulation years (e.g. 2019, 2021, 2023) have structurally different documents with different course codes and credit distributions.

**Consequence:** Students rely on informal peer advice or guesswork, leading to registration errors, missed prerequisites, and incorrect credit counts.

### 2.2 Buried Notices and Missed Deadlines

University notices and circulars — covering examination schedules, registration deadlines, fee payments, event announcements, policy amendments — are distributed through disconnected channels: notice boards, department emails, and institutional portals that may not aggregate cleanly. A revised notice may circulate without clear indication that an earlier version has been superseded. Critical deadlines are embedded in PDF prose rather than structured calendar data.

**Consequence:** Students miss actionable deadlines. Revised instructions contradict earlier ones. There is no single authoritative source that tracks the history of a notice.

### 2.3 Unindexed Previous-Year Question Papers

Previous-year question papers are stored as department-wise PDF archives organised by year and exam type. No cross-sectional index exists: a student preparing for a topic cannot retrieve questions on that topic from across multiple years and branches simultaneously. Many papers are scanned images. Questions and sub-questions have no independent identity — they exist only as page regions in a PDF.

**Consequence:** Exam preparation is inefficient. Students cannot determine question frequency across years or identify topics consistently tested across branches offering the same course.

---

## 03. Proposed Solution

Campus Knowledge OS unifies the three problem domains under a single backend infrastructure while keeping each intelligence engine architecturally distinct.

```
Authorised Institutional Documents
         │
         ▼
┌─────────────────────────────────────────────────────┐
│              Shared Ingestion Pipeline               │
│   File monitoring · SHA-256 dedup · OCR · Parsing   │
└──────────────┬─────────────────┬────────────────────┘
               │                 │
   ┌───────────▼────┐  ┌─────────▼────────┐  ┌────────────────┐
   │  Curriculum    │  │    Notice        │  │  PYQ           │
   │  Intelligence  │  │  Intelligence    │  │  Intelligence  │
   └───────────┬────┘  └─────────┬────────┘  └───────┬────────┘
               │                 │                   │
         ┌─────▼─────────────────▼───────────────────▼──────┐
         │        Shared PostgreSQL + pgvector Store          │
         │   Structured records · Chunk embeddings · Audit   │
         └─────────────────────────┬─────────────────────────┘
                                   │
                        ┌──────────▼──────────┐
                        │  FastAPI Backend     │
                        │  Auth · RBAC · RAG  │
                        └──────────┬──────────┘
                                   │
                        ┌──────────▼──────────┐
                        │  Next.js Frontend   │
                        └─────────────────────┘
```

Each intelligence engine handles the domain-specific processing required to convert raw PDFs into queryable, structured knowledge — but they share the same embedding infrastructure, retrieval components, and answer generation pipeline.

---

## 04. Product Capabilities

The table below reflects the full approved scope. Implementation status is indicated for every feature.

**Status Legend:** `Planned` · `In Progress` · `Implemented`

### 4.1 Curriculum Intelligence

| Capability | Description | Status |
|---|---|---|
| Hierarchical PDF extraction | Structural detection of semester blocks, course tables, unit outlines | Planned |
| L-T-P-C parsing | Extract lecture/tutorial/practical/credit allocations | Planned |
| PE / NPE separation | Identify and index professional and non-professional elective groups | Planned |
| Prerequisite extraction | Parse prerequisite chains from tabular and prose formats | Planned |
| Multi-regulation support | Tag all content with regulation year and department | Planned |
| Semantic chunk generation | Curriculum-aware hierarchical chunking (not fixed-token) | Planned |
| Embedding and vector storage | pgvector storage with metadata filters | Planned |
| RAG-based question answering | Retrieval-augmented generation over curriculum chunks | Planned |
| Citation and page reference | Every answer references source document, section, and page | Planned |
| Abstention on uncertainty | Explicit refusal when evidence is absent or conflicting | Planned |

### 4.2 Notice Intelligence

| Capability | Description | Status |
|---|---|---|
| Automated file ingestion | Watch approved directories for new notice uploads | Planned |
| SHA-256 deduplication | Detect re-uploads of identical documents | Planned |
| OCR for scanned notices | Extract text from image-only PDFs | Planned |
| Metadata extraction | Identify dates, venues, audiences, required actions | Planned |
| Version detection | Identify revised notices and link them to prior versions | Planned |
| Superseded notice handling | Mark earlier versions and preserve comparison history | Planned |
| Administrator verification | Human-in-the-loop approval before notice is surfaced | Planned |
| Personalised feeds | Filter notices by department, year, role | Planned |
| Student-confirmed reminders | Action-item extraction with deadline reminders | Planned |

### 4.3 PYQ Intelligence

| Capability | Description | Status |
|---|---|---|
| PDF extraction with layout preservation | Extract questions preserving formatting and sub-questions | Planned |
| Individual question boundary detection | Segment papers into individually addressable questions | Planned |
| OCR for scanned papers | Handle both digital and scanned PYQ PDFs | Planned |
| Multi-attribute tagging | Tag each question with subject, topic, unit, branch, year, exam type, marks | Planned |
| Semantic question indexing | Embed questions for topic-based retrieval | Planned |
| Cross-branch aggregation | Retrieve matching questions across branches and regulation years | Planned |
| Original page references | Link retrieved questions to source PDF page or image region | Planned |

### 4.4 Shared Platform Infrastructure

| Capability | Description | Status |
|---|---|---|
| Unified document store | Single PostgreSQL schema for all document types | Planned |
| Role-based access control | Access decisions enforced before evidence retrieval | Planned |
| Background job processing | Async ingestion via Redis/RQ queue | Planned |
| Audit logging | Full audit trail for ingestion, verification, and query events | Planned |
| REST API | Versioned FastAPI endpoints for all platform operations | Planned |
| Web interface | Next.js frontend with server-side rendering | Planned |

### 4.5 Trust, Security and Governance

| Capability | Description | Status |
|---|---|---|
| Source-only answers | LLM grounded exclusively on retrieved authorised documents | Planned |
| Document-level permissions | Access enforcement per document, not per module | Planned |
| Human deadline verification | Extracted deadlines require administrator confirmation | Planned |
| Citation validation | Citations checked against retrieved chunks before response | Planned |
| Explicit abstention | Model instructed and evaluated to refuse on missing evidence | Planned |
| Auditability | Every response linked to retrieved chunks and original documents | Planned |

---

## 05. Interface Preview

> **Note — Screenshots Pending Initial Prototype**
>
> No working UI exists at this stage of the project. This section is reserved for interface captures from the first functioning prototype. The layout below defines the structure for future additions.

```
assets/
└── screenshots/
    ├── 01-curriculum-query.png       # [pending — Phase 1 prototype]
    ├── 02-citation-panel.png         # [pending — Phase 1 prototype]
    ├── 03-notice-feed.png            # [pending — Phase 3]
    ├── 04-notice-diff-view.png       # [pending — Phase 3]
    ├── 05-pyq-topic-search.png       # [pending — Phase 5]
    └── 06-pyq-source-reference.png   # [pending — Phase 5]
```

---

## 06. System Architecture

> **Proposed Architecture** — Diagrams represent the intended design. Implementation is in progress beginning with the Curriculum Intelligence prototype.

### 6.1 High-Level System Architecture

```mermaid
graph TD
    subgraph Client["Client Layer"]
        UI["Next.js + TypeScript\nWeb Application"]
    end

    subgraph API["API Layer"]
        GW["FastAPI\nREST API v1"]
        AUTH["Auth Middleware\nJWT + RBAC"]
    end

    subgraph Engines["Intelligence Engines"]
        CE["Curriculum\nIntelligence Engine"]
        NE["Notice\nIntelligence Engine"]
        PE["PYQ\nIntelligence Engine"]
    end

    subgraph Processing["Document Processing"]
        ING["Ingestion\nPipeline"]
        OCR["Tesseract OCR"]
        PARSE["PyMuPDF\nParser"]
        CHUNK["Domain-Aware\nChunker"]
        EMB["Embedding\nService"]
    end

    subgraph Storage["Data Layer"]
        PG["PostgreSQL 16\nRelational Store"]
        VEC["pgvector\nVector Store"]
        REDIS["Redis\nJob Queue"]
    end

    subgraph External["External / Authorised Sources"]
        DOCS["Approved Institutional\nDocuments"]
        LLM["LLM Provider\nGrounded Generation"]
    end

    UI --> GW
    GW --> AUTH
    AUTH --> CE
    AUTH --> NE
    AUTH --> PE
    CE --> ING
    NE --> ING
    PE --> ING
    ING --> PARSE
    ING --> OCR
    ING --> CHUNK
    CHUNK --> EMB
    EMB --> VEC
    ING --> PG
    CE --> PG
    CE --> VEC
    NE --> PG
    NE --> VEC
    PE --> PG
    PE --> VEC
    ING --> REDIS
    DOCS --> ING
    CE --> LLM
    NE --> LLM
    PE --> LLM
```

### 6.2 Document Ingestion Pipeline

```mermaid
sequenceDiagram
    participant FS as File System<br/>(Authorised Source)
    participant WM as File Watcher
    participant DED as SHA-256<br/>Deduplicator
    participant PARSE as PyMuPDF<br/>Parser
    participant OCR as Tesseract OCR
    participant CHUNK as Domain Chunker
    participant EMB as Embedding Service
    participant DB as PostgreSQL
    participant VEC as pgvector

    FS->>WM: New document detected
    WM->>DED: Compute and check hash
    DED-->>WM: Duplicate? Skip : Continue
    WM->>DB: Register document record (status: processing)
    WM->>PARSE: Extract text and structure
    PARSE-->>WM: Text + layout metadata
    WM->>OCR: Handle image-only pages
    OCR-->>WM: OCR text
    WM->>CHUNK: Apply domain-aware chunking
    CHUNK-->>WM: Structured chunk objects with metadata
    WM->>EMB: Generate embeddings per chunk
    EMB-->>WM: Embedding vectors
    WM->>DB: Persist chunk records + metadata
    WM->>VEC: Store embedding vectors
    WM->>DB: Update document status (status: indexed)
```

### 6.3 Query and Retrieval Pipeline

```mermaid
sequenceDiagram
    participant U as User
    participant API as FastAPI
    participant RBAC as RBAC Guard
    participant QP as Query Processor
    participant RET as Retriever
    participant VEC as pgvector
    participant DB as PostgreSQL
    participant GEN as Grounded Generator
    participant LLM as LLM

    U->>API: Natural language query + user context
    API->>RBAC: Authenticate and resolve permitted document scope
    RBAC-->>API: Authorised document IDs and filters
    API->>QP: Query + authorised scope
    QP->>QP: Classify query intent and extract metadata filters
    QP->>RET: Structured retrieval request
    RET->>VEC: Semantic vector search (within authorised scope)
    VEC-->>RET: Top-k candidate chunks
    RET->>DB: Fetch chunk metadata and source references
    DB-->>RET: Enriched chunk objects
    RET->>RET: Rerank by relevance and metadata match
    RET-->>GEN: Final evidence set with citations
    GEN->>LLM: Grounded generation prompt (retrieved context only)
    LLM-->>GEN: Candidate answer
    GEN->>GEN: Validate citations against evidence set
    alt Evidence supports answer
        GEN-->>U: Answer + verified source citations
    else Evidence absent or conflicting
        GEN-->>U: Explicit abstention with explanation
    end
```

### 6.4 Curriculum Intelligence — Internal Architecture

```mermaid
graph TD
    PDF["Curriculum PDF\n(Regulation + Department)"]
    EXT["Structure Extractor\nPyMuPDF"]
    DET["Layout Classifier\nSemester / Table / Prose"]
    TBL["Table Processor\nL-T-P-C, PE/NPE grids"]
    SYL["Syllabus Parser\nUnit-wise content"]
    PRE["Prerequisite Extractor"]
    META["Metadata Tagger\nRegulation · Dept · Semester · Course"]
    CHUNK["Hierarchical Chunker\nCourse-aware boundaries"]
    EMB["Embedding Generator"]
    PG["PostgreSQL\nCurriculum records"]
    VEC["pgvector\nCurriculum embeddings"]

    PDF --> EXT
    EXT --> DET
    DET --> TBL
    DET --> SYL
    DET --> PRE
    TBL --> META
    SYL --> META
    PRE --> META
    META --> CHUNK
    CHUNK --> EMB
    EMB --> VEC
    META --> PG
```

### 6.5 Notice Intelligence — Internal Architecture

```mermaid
graph TD
    SRC["Approved Notice Source"]
    WATCH["File Watcher"]
    DED["SHA-256 Deduplicator"]
    OCR["OCR Layer\n(scanned notices)"]
    MEXT["Metadata Extractor\ndates · venues · audience · actions"]
    VER["Version Comparator\ndiff against prior version"]
    SUP["Superseded Handler\nretire old, link new"]
    ADMIN["Administrator Verification\nhuman-in-the-loop"]
    IDX["Notice Indexer"]
    FEED["Personalised Feed\ndept · role · year filters"]

    SRC --> WATCH
    WATCH --> DED
    DED --> OCR
    OCR --> MEXT
    MEXT --> VER
    VER --> SUP
    SUP --> ADMIN
    ADMIN --> IDX
    IDX --> FEED
```

### 6.6 PYQ Intelligence — Internal Architecture

```mermaid
graph TD
    PDF["PYQ PDF\n(dept · year · exam type)"]
    EXT["Text + Layout Extractor\nPyMuPDF"]
    OCR["OCR Layer\n(scanned papers)"]
    QB["Question Boundary Detector\nQ1/Q2/a/b/i/ii detection"]
    TAG["Multi-attribute Tagger\nsubject · topic · unit · marks · branch · year"]
    IDX["Question-level Indexer"]
    EMB["Embedding Generator\nper question"]
    VEC["pgvector\nQuestion embeddings"]
    PG["PostgreSQL\nQuestion metadata records"]
    REF["Source Page Reference\noriginal PDF + page/region"]

    PDF --> EXT
    PDF --> OCR
    EXT --> QB
    OCR --> QB
    QB --> TAG
    TAG --> IDX
    IDX --> EMB
    EMB --> VEC
    IDX --> PG
    IDX --> REF
```

### 6.7 Deployment Architecture

```mermaid
graph LR
    subgraph Dev["Development (Local)"]
        DC["Docker Compose\nAll services"]
    end

    subgraph Services["Containerised Services"]
        FE["frontend:3000\nNext.js"]
        BE["backend:8000\nFastAPI"]
        WK["worker\nRQ Worker"]
        DB["postgres:5432\nPostgreSQL + pgvector"]
        RD["redis:6379\nJob Queue"]
    end

    subgraph Planned["Production (Planned)"]
        REV["Reverse Proxy\nnginx / Caddy"]
        MON["Monitoring\nPrometheus + Grafana"]
    end

    Dev --> Services
    FE --> BE
    BE --> WK
    BE --> DB
    WK --> DB
    WK --> RD
    BE --> RD
    Services --> Planned
```

---

## 07. Technical Deep Dive

### 7.1 Curriculum Processing

University curriculum PDFs have strong internal structure, but that structure is encoded visually in table layouts, section headings, and paragraph conventions rather than in machine-readable metadata. Fixed-token chunking destroys this structure: a 512-token chunk that cuts across a course table returns partial L-T-P-C data and misleads retrieval.

**Structural detection strategy (proposed):**

1. **Page classification** — Each page is classified as: cover/index, semester header, course-list table, syllabus content, elective grouping, or appendix. Classification uses layout geometry (column count, row density, font size) extracted via PyMuPDF.

2. **Table extraction** — L-T-P-C tables, PE/NPE groupings, and course-code tables are extracted as structured data records (not prose). Each row becomes a typed `CourseRecord` with fields: `code`, `name`, `l`, `t`, `p`, `c`, `type` (core/PE/NPE), `semester`, `regulation`, `department`.

3. **Syllabus parsing** — Unit-wise syllabus content (Unit I–V) is segmented by unit heading detection. Each unit block becomes a `SyllabusChunk` linked to its parent `CourseRecord`.

4. **Prerequisite extraction** — Prerequisites stated in prose or footnotes are extracted and linked relationally, enabling prerequisite-chain queries.

5. **Hierarchical chunking** — Chunks respect document structure: a chunk never spans two semesters, two courses, or a course-record and an unrelated syllabus block. This preserves semantic coherence during retrieval.

6. **Metadata propagation** — Every chunk inherits regulation year, department code, semester number, and course code as structured filter fields in pgvector. Retrieval can be scoped by any combination of these.

**Example: a user asks for the prerequisites of a specific course.** Rather than semantic search alone, the system performs a structured lookup on `CourseRecord.prerequisites` for that code, filtered by regulation and department — returning an exact answer, not a similarity-matched approximation.

### 7.2 RAG and Retrieval

The retrieval pipeline follows a multi-stage architecture designed for high precision over institutional documents.

**Stage 1 — Query understanding:**  
The user query is classified by intent: course lookup, credit query, elective listing, syllabus content, notice retrieval, PYQ search. Intent classification routes the query to the appropriate retrieval path and determines which metadata filters to apply before vector search.

**Stage 2 — Authorised scope resolution:**  
Before any retrieval occurs, the authenticated user's permitted document scope is resolved. A student from a specific department and regulation year is restricted to documents authorised for that context. This filter is applied as a hard constraint on the pgvector query — not as a post-retrieval filter.

**Stage 3 — Hybrid retrieval:**  
For queries that benefit from both semantic similarity and structured filtering (e.g. "list all five-credit electives in semester 7 of the 2021 regulation"), the retriever combines:
- pgvector ANN search over chunk embeddings with metadata pre-filters
- Structured SQL queries on relational `CourseRecord` and `NoticeRecord` tables

**Stage 4 — Reranking:**  
Candidate chunks are reranked by a cross-encoder or rule-based scorer to prefer chunks that contain the exact structural element (e.g., a row of the course table) over chunks that merely discuss the topic.

**Stage 5 — Context construction and grounded generation:**  
The LLM receives only the retrieved, authorised, reranked evidence. The generation prompt explicitly instructs the model to: cite only the provided context, state the source document and page, and abstain if the evidence is insufficient. Citations are validated against the evidence set before the response is returned to the user.

**Abstention conditions:**
- Retrieved chunks contain no relevant evidence.
- Evidence from multiple chunks conflicts (e.g., two versions of the same notice disagree on a date).
- The query touches a domain outside the user's authorised scope.
- Confidence in retrieval quality is below a configured threshold.

### 7.3 Notice Processing

Notices present two distinct processing challenges: detecting that a new document is genuinely new (not a re-upload), and detecting that a new document revises an earlier one.

**Deduplication:** SHA-256 hash of the raw file. An identical file uploaded twice is silently discarded; the ingestion audit log records the duplicate detection.

**Revision detection (proposed):** When a new notice passes deduplication, it is compared against existing notices with similar subject-line or title metadata. Structural diff (via text similarity and date-field comparison) flags likely revisions. A flagged document is not immediately surfaced; it enters an administrator verification queue with a side-by-side comparison view showing changed dates, changed instructions, and superseded text.

**Metadata extraction:** Dates, venues, deadlines, and target audiences are extracted using a combination of regex patterns and LLM extraction over the OCR text. All extracted deadlines are tagged as `unverified` until an administrator confirms them.

**Version history:** Each notice family maintains a linked version chain. Queries against notices always return the current active version, with the full version history accessible to authorised administrators.

### 7.4 PYQ Processing

The core challenge in PYQ processing is question boundary detection: distinguishing Q1(a), Q1(b)(i), Q1(b)(ii) as distinct addressable units rather than treating an entire page as a single chunk.

**Boundary detection (proposed):** A rule-based parser identifies question delimiters using typographic patterns common to university question papers: numbered/lettered question markers, marks annotations (e.g. `[8M]`, `(5 marks)`), and sub-question indentation. The parser produces a tree of `QuestionNode` objects: `{question_number, sub_question, text, marks, page_number, bbox}`.

**Multi-attribute tagging:** Each `QuestionNode` is tagged with: subject code, topic (mapped against the curriculum syllabus), unit number, branch, academic year, exam type (mid-semester/end-semester/supplementary), and allocated marks.

**Cross-branch retrieval:** Because multiple branches may offer the same course or closely related courses, the retrieval index supports cross-branch queries. A student can ask for all questions on a specific topic across all available branches and years — the query returns results ranked by topical relevance, with branch and year provenance visible.

**Source references:** Every retrieved question includes a reference to its source PDF, page number, and bounding box region. The UI can render the original PDF page region alongside the extracted question text.

### 7.5 Access Control and Information Governance

Access control in Campus Knowledge OS is enforced at the data layer, not at the presentation layer.

**Authentication:** JWT-based session tokens issued on successful login. Token claims include user ID, role, department, regulation year, and permitted document scope identifiers.

**Role-based access control (RBAC):**

| Role | Permitted Access |
|---|---|
| `student` | Curriculum documents for their own dept/regulation; published notices relevant to their audience; PYQs for their branch |
| `faculty` | Same as student, plus broader notice access across relevant departments |
| `department_admin` | Department-scoped document upload, administrator verification, notice publication |
| `platform_admin` | Full document access, ingestion management, audit log access |

**Document-level permissions:** Each document record carries a `permitted_roles` and `permitted_departments` field. Access is checked at the document record level before any associated chunks are retrieved from pgvector. A student from Department A cannot receive curriculum chunks from Department B's restricted documents, even if a semantic similarity search would otherwise surface them.

**Source-grounded generation:** The LLM generation step receives only the chunks that passed access control. The model cannot reference or reveal information from documents outside the user's authorised scope, because those documents' chunks are never present in its context.

**Separation of concerns:**
- *Authentication* establishes identity.
- *RBAC* maps identity to roles.
- *Document-level permissions* map roles to specific documents.
- *Retrieval scoping* enforces document permissions before vector search.
- *Citation validation* ensures the generated answer references only retrieved, authorised evidence.

---

## 08. Database Design

Campus Knowledge OS uses a single PostgreSQL database with the pgvector extension. Structured relational data (document records, course records, notice metadata, user accounts) is stored in typed tables. Semantic content (curriculum chunks, notice text, question text) is represented through embedding vectors stored as `vector(N)` columns in pgvector.

The separation principle is: **if the information can be precisely queried with SQL, it belongs in a structured column; if it must be retrieved by semantic similarity, it is embedded.** Both representations coexist and are joined at query time.

> **Status — Schema is Proposed.** The tables below represent the target design. Implementation has not yet started.

### 8.1 Entity-Relationship Diagram

```mermaid
erDiagram
    USERS {
        uuid id PK
        varchar email
        varchar hashed_password
        varchar role
        varchar department_code
        varchar regulation_year
        timestamp created_at
    }

    DOCUMENTS {
        uuid id PK
        varchar filename
        varchar sha256_hash
        varchar doc_type
        varchar status
        uuid uploaded_by FK
        timestamp ingested_at
        jsonb permitted_roles
        jsonb permitted_departments
    }

    CURRICULUM_COURSES {
        uuid id PK
        uuid document_id FK
        varchar course_code
        varchar course_name
        int lecture_hours
        int tutorial_hours
        int practical_hours
        int credits
        varchar course_type
        int semester
        varchar regulation_year
        varchar department_code
        text prerequisites_raw
    }

    CURRICULUM_CHUNKS {
        uuid id PK
        uuid document_id FK
        uuid course_id FK
        text content
        varchar chunk_type
        int page_number
        jsonb metadata
        vector embedding
    }

    NOTICES {
        uuid id PK
        uuid document_id FK
        varchar title
        varchar audience_scope
        date effective_date
        boolean is_active
        uuid supersedes_id FK
        boolean admin_verified
        uuid verified_by FK
        timestamp verified_at
    }

    NOTICE_CHUNKS {
        uuid id PK
        uuid notice_id FK
        text content
        int page_number
        vector embedding
    }

    NOTICE_EXTRACTED_ACTIONS {
        uuid id PK
        uuid notice_id FK
        text action_description
        date deadline
        boolean deadline_verified
    }

    PYQ_PAPERS {
        uuid id PK
        uuid document_id FK
        varchar subject_code
        varchar branch
        varchar regulation_year
        int academic_year
        varchar exam_type
        varchar semester
    }

    PYQ_QUESTIONS {
        uuid id PK
        uuid paper_id FK
        varchar question_number
        varchar sub_question
        text question_text
        int marks
        int page_number
        jsonb bbox
        varchar topic_tag
        int unit_number
        vector embedding
    }

    AUDIT_LOG {
        uuid id PK
        uuid user_id FK
        varchar action
        varchar entity_type
        uuid entity_id
        jsonb context
        timestamp created_at
    }

    USERS ||--o{ DOCUMENTS : "uploads"
    USERS ||--o{ AUDIT_LOG : "generates"
    DOCUMENTS ||--o{ CURRICULUM_COURSES : "contains"
    DOCUMENTS ||--o{ CURRICULUM_CHUNKS : "produces"
    CURRICULUM_COURSES ||--o{ CURRICULUM_CHUNKS : "scoped to"
    DOCUMENTS ||--|| NOTICES : "describes"
    NOTICES ||--o{ NOTICE_CHUNKS : "produces"
    NOTICES ||--o{ NOTICE_EXTRACTED_ACTIONS : "contains"
    NOTICES }o--o| NOTICES : "supersedes"
    DOCUMENTS ||--|| PYQ_PAPERS : "describes"
    PYQ_PAPERS ||--o{ PYQ_QUESTIONS : "contains"
```

### 8.2 Key Design Decisions

| Decision | Rationale |
|---|---|
| Single PostgreSQL database | Avoids distributed consistency problems at this stage; pgvector extension eliminates a separate vector database dependency |
| `vector(N)` in chunk tables | Keeps embeddings co-located with metadata; enables `JOIN`-based access control filtering before vector search |
| SHA-256 in DOCUMENTS | Prevents duplicate ingestion; enables content-addressed document identity |
| `permitted_roles` / `permitted_departments` as JSONB | Flexible permission assignment without a separate ACL table per document |
| Versioning via `supersedes_id` in NOTICES | Simple linked-list version chain; avoids temporal table complexity |
| `bbox` as JSONB in PYQ_QUESTIONS | Preserves page region for source rendering without a fixed schema |

---

## 09. Technology Stack

### 9.1 Core Stack

| Component | Technology | Version | Purpose | Selection Rationale |
|---|---|---|---|---|
| Frontend | Next.js + TypeScript | 14+ | Web application, SSR | Server-side rendering for citation-rich pages; TypeScript for correctness |
| Backend API | FastAPI | 0.110+ | REST API, async request handling | Native async, automatic OpenAPI docs, Pydantic validation |
| Document Processing | PyMuPDF (fitz) | 1.24+ | PDF text and layout extraction | Layout-aware extraction; bbox access; significantly faster than pdfplumber for large PDFs |
| OCR | Tesseract OCR | 5.x | Text extraction from scanned documents | Open-source, well-supported, integrates with pytesseract |
| RAG Framework | LlamaIndex | 0.10+ | Index construction, retrieval, query pipeline | Native pgvector integration; LLM-agnostic; supports custom chunking strategies |
| Relational Store | PostgreSQL | 16+ | Structured data, document records, audit log | ACID compliance; native pgvector support; avoids polyglot persistence at this scale |
| Vector Extension | pgvector | 0.7+ | Embedding storage and ANN search | Eliminates Qdrant/Weaviate/Pinecone dependency; metadata pre-filtering with SQL |
| Background Jobs | Redis + RQ | Redis 7.x | Async ingestion queue, job scheduling | Lightweight; sufficient for ingestion job volume; avoids Celery complexity |
| Containerisation | Docker Compose | — | Local development orchestration | Consistent environment across team members |

### 9.2 LLM and Embedding (Under Evaluation)

| Component | Options Under Evaluation | Notes |
|---|---|---|
| LLM provider | Google Gemini API, OpenAI GPT-4o, locally hosted Ollama | Selection pending cost, latency, and institutional data policy evaluation |
| Embedding model | text-embedding-3-small, Gemini text-embedding-004, nomic-embed-text | Embedding dimension must be fixed before schema creation |

### 9.3 Intentional Exclusions

| Technology | Excluded Because |
|---|---|
| Separate vector database (Qdrant, Pinecone) | pgvector is sufficient at this scale; avoids operational complexity |
| Kafka / event streaming | Ingestion volume does not justify streaming infrastructure |
| Kubernetes | Out of scope for the current project phase |
| Graph database | Prerequisite relationships are modest in complexity; relational foreign keys are sufficient |
| Microservices split | A modular monolith is easier to develop, test, and reason about at team size of five |

---

## 10. Repository Structure

The repository currently contains only the initial README. The structure below represents the **intended layout** for the full project. Items marked `[planned]` do not yet exist.

```
Campus-Knowledge-OS/
├── README.md                          # This file
├── docker-compose.yml                 # [planned] Local development orchestration
├── .env.example                       # [planned] Environment variable template
│
├── frontend/                          # [planned] Next.js + TypeScript application
│   ├── src/
│   │   ├── app/                       # Next.js App Router pages
│   │   ├── components/                # Reusable UI components
│   │   ├── lib/                       # API client, utilities
│   │   └── types/                     # Shared TypeScript types
│   ├── public/
│   ├── package.json
│   └── tsconfig.json
│
├── backend/                           # [planned] FastAPI application
│   ├── app/
│   │   ├── main.py                    # FastAPI app entry point
│   │   ├── api/
│   │   │   ├── v1/
│   │   │   │   ├── auth.py            # Authentication endpoints
│   │   │   │   ├── curriculum.py      # Curriculum query endpoints
│   │   │   │   ├── notices.py         # Notice endpoints
│   │   │   │   ├── pyq.py             # PYQ endpoints
│   │   │   │   ├── chat.py            # Unified query/RAG endpoint
│   │   │   │   └── admin.py           # Administration endpoints
│   │   ├── core/
│   │   │   ├── config.py              # Settings (Pydantic BaseSettings)
│   │   │   ├── security.py            # JWT, RBAC enforcement
│   │   │   └── database.py            # SQLAlchemy async engine
│   │   ├── models/                    # SQLAlchemy ORM models
│   │   ├── schemas/                   # Pydantic request/response models
│   │   ├── services/
│   │   │   ├── curriculum/            # Curriculum intelligence service
│   │   │   ├── notices/               # Notice intelligence service
│   │   │   └── pyq/                   # PYQ intelligence service
│   │   └── workers/                   # RQ background job definitions
│   ├── requirements.txt
│   └── alembic/                       # Database migrations
│
├── processing/                        # [planned] Document processing pipelines
│   ├── curriculum/
│   │   ├── extractor.py               # PyMuPDF-based structure extractor
│   │   ├── chunker.py                 # Hierarchical curriculum chunker
│   │   └── tagger.py                  # Metadata tagger
│   ├── notices/
│   │   ├── watcher.py                 # File system watcher
│   │   ├── metadata_extractor.py
│   │   └── version_comparator.py
│   └── pyq/
│       ├── boundary_detector.py       # Question boundary parser
│       └── tagger.py
│
├── docs/                              # [planned] Extended documentation
│   ├── architecture.md
│   ├── curriculum-engine.md
│   ├── notice-engine.md
│   ├── pyq-engine.md
│   ├── database-schema.md
│   ├── api-reference.md
│   ├── development-guide.md
│   ├── evaluation-strategy.md
│   └── security-and-access-control.md
│
└── assets/
    └── screenshots/                   # [pending — post-prototype]
```

---

## 11. API Architecture

> All endpoints below are **proposed**. No implementation exists yet.

The API follows REST conventions with versioning under `/api/v1/`. All responses include a `request_id` for audit traceability. Error responses follow a consistent schema with `code`, `message`, and `details` fields.

### 11.1 Authentication

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/auth/login` | Credential authentication; returns JWT |
| `POST` | `/api/v1/auth/refresh` | Refresh access token |
| `POST` | `/api/v1/auth/logout` | Invalidate session |

**Example — Login request:**
```json
POST /api/v1/auth/login
{
  "email": "student@university.edu",
  "password": "..."
}
```
**Response:**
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
  }
}
```

### 11.2 Curriculum Queries

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/curriculum/query` | Natural language query over curriculum documents |
| `GET` | `/api/v1/curriculum/courses` | List courses with optional filters |
| `GET` | `/api/v1/curriculum/courses/{code}` | Retrieve a specific course record |
| `GET` | `/api/v1/curriculum/electives` | List PE/NPE groups for a regulation/semester |

**Example — Curriculum query:**
```json
POST /api/v1/curriculum/query
{
  "query": "What are the prerequisites for Advanced Algorithms in the 2021 regulation?",
  "regulation_year": "2021",
  "department_code": "CSE"
}
```
**Response (proposed schema):**
```json
{
  "answer": "Advanced Algorithms (21CS601) requires completion of Design and Analysis of Algorithms (21CS401).",
  "citations": [
    {
      "document_id": "uuid",
      "document_name": "CSE-2021-Curriculum-Handbook.pdf",
      "page": 47,
      "section": "Semester VI — Course Prerequisites",
      "excerpt": "21CS601 — Advanced Algorithms: Prerequisite: 21CS401"
    }
  ],
  "confidence": "high",
  "request_id": "uuid"
}
```

### 11.3 Notice Queries

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/notices` | List active notices (filtered by user scope) |
| `GET` | `/api/v1/notices/{id}` | Retrieve a specific notice |
| `GET` | `/api/v1/notices/{id}/history` | Retrieve version history for a notice |
| `POST` | `/api/v1/notices/query` | Natural language search over notice content |

### 11.4 PYQ Queries

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/pyq/search` | Topic-based question retrieval across years/branches |
| `GET` | `/api/v1/pyq/papers` | List available papers by branch/year/exam type |
| `GET` | `/api/v1/pyq/questions/{id}` | Retrieve a specific question with source reference |

### 11.5 Administration

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/admin/documents/ingest` | Trigger ingestion for an uploaded document |
| `GET` | `/api/v1/admin/documents` | List documents with ingestion status |
| `POST` | `/api/v1/admin/notices/{id}/verify` | Administrator notice verification |
| `GET` | `/api/v1/admin/audit-log` | Query the audit log |

---

## 12. Evaluation and Quality Assurance

Evaluation is treated as a first-class project deliverable, not an afterthought.

### 12.1 Benchmark Dataset

A manually curated set of 50+ verified question-answer pairs will be constructed for the first curriculum prototype. Each benchmark item includes:

- The natural language query.
- The expected answer.
- The specific source document, section, and page from which the answer can be verified.
- The metadata filters (regulation, department, semester) that should constrain retrieval.

Benchmark construction is part of Phase 1 deliverables. All benchmark answers are verified against the actual curriculum PDF by a human reviewer before being committed.

### 12.2 Evaluation Dimensions

| Dimension | Description | Method |
|---|---|---|
| Extraction completeness | Do structured fields (code, name, L-T-P-C, type) extract correctly? | Exact-match against manually parsed ground truth |
| Retrieval relevance | Are the top-k retrieved chunks relevant to the query? | NDCG@k over annotated relevance labels |
| Answer correctness | Does the generated answer match the expected answer? | Human evaluation + BERTScore |
| Citation accuracy | Do cited documents/pages actually contain the stated content? | Automated verification against source chunks |
| Regulation/department filtering | Does RBAC correctly scope retrieval? | Adversarial test queries across role boundaries |
| PE/NPE separation | Are electives correctly classified and retrieved? | Category-accuracy over elective-focused benchmark subset |
| Abstention accuracy | Does the system abstain when evidence is absent? | Precision/recall of abstention decisions over unanswerable queries |
| Unauthorised access | Are cross-role access attempts correctly rejected? | Penetration test suite over RBAC-scoped endpoints |

### 12.3 Acceptance Criteria

> These are **project acceptance targets**, not measured achievements. No evaluation has been conducted yet.

| Metric | Target | Rationale |
|---|---|---|
| Curriculum extraction field accuracy | 100% on the designated test curriculum PDF | Factual errors in credit data are unacceptable |
| Notice ingestion latency | < 60 seconds from file deposit to indexed state | Timely notice delivery is a core requirement |
| Citation accuracy | ≥ 90% of citations verifiable in source document | Citations are the trust mechanism |
| Hallucinated official rules or deadlines | 0% | Zero tolerance on fabricated institutional facts |
| PYQ retrieval coverage | Questions from ≥ 3 academic years and ≥ 2 branches for tested subjects | Demonstrates cross-corpus retrieval |
| Abstention on out-of-scope queries | Precision ≥ 0.90, Recall ≥ 0.85 | Prevents confident wrong answers |

### 12.4 Continuous Quality Checks

Each development phase includes:
- Unit tests for extraction and chunking logic.
- Integration tests for retrieval pipeline with synthetic documents.
- Adversarial tests for access control boundaries.
- Benchmark evaluation run before any new module is marked as complete.

---

## 13. Security, Privacy and Responsible AI

### 13.1 Source Authority

The system is designed around a closed, institutionally approved document corpus:

- Only documents explicitly deposited by authorised administrators enter the ingestion pipeline.
- No automated scraping of institutional portals, learning management systems, or public web sources is performed or planned.
- No confidential student academic records, grades, or personal data are ingested.

### 13.2 Server-Side Access Enforcement

Access control decisions are made on the server. The client receives only the data it is authorised to see:

- JWT claims are validated on every request.
- Document permissions are evaluated against the requesting user's role and department before retrieval executes.
- No document content or chunk text is returned to an unauthorised caller under any retrieval path.

### 13.3 Responsible AI Constraints

The LLM component operates under explicit constraints:

| Constraint | Implementation |
|---|---|
| No model memory as authority | LLM receives only retrieved, verified context — no reliance on parametric knowledge for factual claims |
| Abstention over fabrication | Generation prompt instructs the model to state uncertainty; abstention is evaluated as a first-class metric |
| Citation obligation | Every factual claim in a generated answer must reference a specific retrieved chunk |
| Human deadline verification | Extracted deadlines from notices are tagged `unverified` until an administrator confirms them |
| Auditability | Every generated response is linked to its evidence set, enabling post-hoc verification |

### 13.4 Data Handling

- No student interaction history is stored beyond what is necessary for session management.
- Audit logs are write-once and administrator-accessible.
- Embedding vectors are derived from authorised institutional documents only.

---

## 14. Development Roadmap

| Phase | Scope | Status |
|---|---|---|
| **Phase 0** — Architecture & Data Preparation | Finalize schema, development environment, Docker setup, select embedding model, obtain test curriculum PDF, build benchmark dataset | In Progress |
| **Phase 1** — Curriculum Prototype | Process one curriculum PDF end-to-end: extraction → chunking → embedding → pgvector storage → RAG query → citation display | Planned |
| **Phase 2** — Curriculum Quality & Validation | Evaluate against 50+ benchmark queries; reach acceptance targets; harden extraction for edge cases; implement RBAC | Planned |
| **Phase 3** — Notice Intelligence | File watcher, SHA-256 dedup, OCR, metadata extraction, version comparison, administrator verification, notice feed | Planned |
| **Phase 4** — Integrated MVP (Curriculum + Notices) | Unified backend, shared retrieval infrastructure, combined frontend, end-to-end integration testing | Planned |
| **Phase 5** — PYQ Intelligence | Question boundary detection, multi-attribute tagging, cross-branch retrieval, source page references | Planned |
| **Phase 6** — Full Platform Testing & Deployment | Full benchmark evaluation across all three engines, security testing, deployment configuration, documentation completion | Planned |

### Future Scope (Beyond Approved Project)

The following capabilities are outside the current approved scope but represent natural extensions:

- LMS / academic portal integration for notice discovery (requires institutional API access).
- Timetable and academic calendar intelligence.
- Cross-institution document comparison.
- Mobile application.
- Faculty-authored annotation and correction workflows.

---

## 15. Local Development Setup

> **Current State:** The repository contains only this README. No application code, Docker configuration, or dependency files exist yet. The setup instructions below describe the **intended workflow** for Phase 1 development. Commands marked `[planned]` cannot be executed until the referenced files are created.

### Prerequisites

| Tool | Version | Purpose |
|---|---|---|
| Python | 3.11+ | Backend and processing |
| Node.js | 20 LTS+ | Frontend |
| Docker | 24+ | Containerised services |
| Docker Compose | 2.x | Local orchestration |
| Git | 2.x | Version control |
| Tesseract | 5.x | OCR (system-level install) |

### Setup (Planned Workflow)

**1. Clone the repository:**
```bash
git clone https://github.com/IDEA-Amrita/Campus-Knowledge-OS.git
cd Campus-Knowledge-OS
```

**2. Configure environment variables** `[planned — file does not yet exist]`:
```bash
cp .env.example .env
# Edit .env with your LLM API key, database credentials, and other settings
```

**3. Start infrastructure services** `[planned — docker-compose.yml does not yet exist]`:
```bash
docker compose up -d postgres redis
```

**4. Set up the backend** `[planned]`:
```bash
cd backend
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
alembic upgrade head           # Apply database migrations
uvicorn app.main:app --reload
```

**5. Set up the frontend** `[planned]`:
```bash
cd frontend
npm install
npm run dev
```

**6. Run the ingestion pipeline on a test document** `[planned]`:
```bash
# Place an approved curriculum PDF in data/input/
python -m processing.curriculum.pipeline --input data/input/curriculum.pdf
```

**7. Run tests** `[planned]`:
```bash
# Backend tests
cd backend && pytest

# Frontend tests
cd frontend && npm test
```

Environment variables that will be required (non-exhaustive):

```
POSTGRES_URL=postgresql+asyncpg://user:pass@localhost:5432/campusos
REDIS_URL=redis://localhost:6379/0
LLM_API_KEY=...
EMBEDDING_MODEL=text-embedding-3-small
JWT_SECRET_KEY=...
ALLOWED_ORIGINS=http://localhost:3000
```

---

## 16. Testing and Contribution Guidelines

### 16.1 Testing Strategy

| Layer | Framework | Scope |
|---|---|---|
| Unit tests | pytest | Extraction, chunking, metadata tagging logic |
| Integration tests | pytest + testcontainers | Retrieval pipeline with real PostgreSQL + pgvector instance |
| API tests | HTTPX + pytest | FastAPI endpoint behaviour, auth boundaries |
| Frontend tests | Vitest + Testing Library | Component behaviour |
| Evaluation tests | Custom benchmark runner | RAG quality metrics against benchmark dataset |

### 16.2 Branching Strategy

```
main              — stable, production-ready code
develop           — integration branch for active development
feature/<name>    — individual feature branches (branch from develop)
fix/<name>        — bug fix branches (branch from develop or main)
docs/<name>       — documentation-only changes
```

Pull requests must target `develop`. Direct commits to `main` are not permitted.

### 16.3 Code Standards

- Python: Black formatting, isort, flake8 (or Ruff as a unified linter).
- TypeScript: ESLint + Prettier.
- Commit messages: Conventional Commits format (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`).
- All new features require accompanying tests.
- All database schema changes must include an Alembic migration.

### 16.4 Pull Request Requirements

- Clear description of the change and its rationale.
- Reference to the relevant issue or task.
- Tests passing in CI.
- At least one reviewer approval.
- No reduction in benchmark evaluation scores (for retrieval-affecting changes).

### 16.5 Reporting Issues

Use GitHub Issues with the following labels:
- `bug` — Incorrect behaviour with reproduction steps.
- `enhancement` — Feature request with use case description.
- `documentation` — Documentation gap or error.
- `evaluation` — Benchmark or quality metric concern.

---

## 17. Known Limitations

| Limitation | Scope | Notes |
|---|---|---|
| Single curriculum PDF only | Phase 1 | Multi-document support is planned for Phase 2+ |
| Curriculum documents currently unsupported | Current | No ingestion pipeline exists yet |
| No live deployment | Current | Local development only; production deployment is Phase 6 |
| OCR quality dependent on scan quality | Structural | Tesseract accuracy degrades on low-resolution or skewed scans |
| LLM provider not yet selected | Phase 0 | Selection pending cost and data policy evaluation |
| No mobile interface | Current phase | Web only; mobile is post-roadmap future scope |
| English-language documents only | Current design | Multi-language curriculum documents are not currently handled |
| Question boundary detection rule-based | Phase 5 design | Will require tuning for each institution's question paper format |

---

## 18. Team and Project Credits

Campus Knowledge OS is developed under the **IDEA (Innovative Design, Engineering and Applications) community at Amrita Vishwa Vidyapeetham**, as a structured five-member engineering project.

| Member | Role | GitHub |
|---|---|---|
| Aadi U R | Project Lead · Architecture Lead | [@aadiur](https://github.com/aadiur) |
| *(Member 2)* | *(Role)* | *(GitHub handle)* |
| *(Member 3)* | *(Role)* | *(GitHub handle)* |
| *(Member 4)* | *(Role)* | *(GitHub handle)* |
| *(Member 5)* | *(Role)* | *(GitHub handle)* |

> **Note:** Team member details are pending confirmation. This table will be updated when all member profiles are provided.

**Organisation:** [IDEA-Amrita](https://github.com/IDEA-Amrita)
**Institution:** Amrita Vishwa Vidyapeetham

---

## 19. License

> **License decision pending.**
>
> No LICENSE file currently exists in this repository. The project team will select an appropriate open-source license before the first working prototype is released. This README will be updated when a license is confirmed.

---

## 20. Acknowledgments

- **PyMuPDF** — For high-quality, layout-aware PDF extraction.
- **LlamaIndex** — For the retrieval and RAG pipeline framework.
- **pgvector** — For enabling vector search within PostgreSQL without introducing a separate vector database.
- **FastAPI** — For the async Python API framework.
- **Tesseract OCR** — For open-source OCR support.
- The broader academic document intelligence research community whose published work informs the design of this system.

---

<div align="center">

*Campus Knowledge OS — built on verified sources, not on assumptions.*

[Back to top](#campus-knowledge-os)

</div>
