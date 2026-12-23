# Curriculum Intelligence Engine

> **Document Status:** Design Specification — implementation is the Phase 1 target.

This document describes the design of the Curriculum Intelligence Engine: how curriculum PDFs are ingested, structured, stored, and queried.

**Current implementation limits:** backend ingestion uses PyMuPDF text extraction and basic heading/paragraph chunking. Scanned-PDF OCR and robust complex-table/cell extraction are pending; course rows can currently be imported through the admin API. The detailed layout and table pipeline below is the target design.

---

## Table of Contents

- [Problem Context](#problem-context)
- [Processing Pipeline](#processing-pipeline)
- [Structural Detection](#structural-detection)
- [Chunking Strategy](#chunking-strategy)
- [Retrieval Design](#retrieval-design)
- [Data Structures](#data-structures)
- [Edge Cases and Known Challenges](#edge-cases-and-known-challenges)

---

## Problem Context

Curriculum PDFs at Amrita Vishwa Vidyapeetham (and most universities) encode rich structured information — semester sequences, course tables, credit allocations, elective groupings, syllabus units, prerequisites — through visual layout conventions rather than machine-readable markup. The same information is not presented identically across regulation years or departments.

A naive PDF-to-text extraction followed by fixed-token chunking destroys this structure. A 512-token chunk that cuts mid-table returns partial L-T-P-C data for some courses and none for others, making it impossible for a retriever to reliably answer "what are the credits for course X?"

The curriculum engine is designed to parse this structure first, then chunk along structural boundaries — not arbitrary token counts.

---

## Processing Pipeline

```mermaid
flowchart TD
    A["Curriculum PDF\n(regulation + department)"] --> B["Page Classifier\nPyMuPDF layout analysis"]
    B --> C{Page Type?}
    C -->|Course list table| D["Table Extractor\nStructured row parsing"]
    C -->|Syllabus content| E["Unit Segmenter\nHeading-based splitting"]
    C -->|Cover / index / appendix| F["Metadata Extractor\nRegulation year, dept, semester"]
    D --> G["CourseRecord Builder\ncode · name · L-T-P-C · type · semester"]
    E --> H["SyllabusChunk Builder\nunit · content · parent course"]
    F --> I["DocumentMetadata\nregulation · dept · version"]
    G --> J["Prerequisite Extractor\nProse and footnote parsing"]
    H --> K["Chunk Assembler\nLinks syllabi to courses"]
    J --> K
    I --> K
    K --> L["Embedding Generator"]
    L --> M["pgvector Storage"]
    K --> N["PostgreSQL — curriculum_courses, curriculum_chunks"]
```

---

## Structural Detection

### Page Classification

Each page is processed by PyMuPDF to extract:
- Text blocks with bounding boxes and font metrics.
- Table-like structures identified by column alignment and row density.
- Heading candidates identified by font size and position.

Pages are classified into:

| Class | Indicators | Action |
|---|---|---|
| `semester_header` | Large font section break; "Semester I / II / III" text | Extract semester number and sequence |
| `course_list_table` | Multiple columns with numeric L-T-P-C values; `Total Credits` row | Table extraction path |
| `syllabus_content` | "Unit I" / "Unit II" headings; numbered topic lists | Unit segmentation path |
| `elective_group` | PE / NPE header followed by course alternatives | Elective group extraction |
| `cover_index_appendix` | Title page, table of contents, regulation references | Metadata extraction only |

### Table Extraction

Course list tables are extracted row-by-row. Each row produces a `CourseRecord`:

```python
@dataclass
class CourseRecord:
    course_code: str
    course_name: str
    lecture_hours: int
    tutorial_hours: int
    practical_hours: int
    credits: int
    course_type: str          # "core" | "PE" | "NPE" | "audit"
    semester: int
    regulation_year: str
    department_code: str
    prerequisites_raw: str    # unparsed; linked after extraction
    source_document_id: UUID
    source_page: int
```

L-T-P-C values are validated (integers, credit formula `C = L + T/2 + P/2` for most regulations). Anomalies are flagged for review rather than silently accepted.

### Elective Group Extraction

Professional Electives (PE) and Non-Professional Electives (NPE) are listed as groups of alternatives. Each group is extracted as:

```python
@dataclass
class ElectiveGroup:
    group_id: str             # e.g., "PE-I", "NPE-II"
    group_type: str           # "PE" | "NPE"
    semester: int
    courses: List[CourseRecord]
    regulation_year: str
    department_code: str
```

A student query for "what are my semester 7 professional elective options" retrieves `ElectiveGroup` records directly — not similarity-matched chunks.

---

## Chunking Strategy

After structured extraction, three types of content enter the chunking stage:

| Chunk Type | Boundaries | Metadata Attached |
|---|---|---|
| `course_summary` | One per `CourseRecord` — combines code, name, L-T-P-C, type, prerequisites | regulation, dept, semester, course_code |
| `syllabus_unit` | One per course-unit pair (e.g., CS6001 Unit II) | regulation, dept, semester, course_code, unit_number |
| `elective_group_summary` | One per elective group | regulation, dept, semester, group_id, group_type |

Chunks are sized to remain under the embedding model's token limit without splitting within a logical unit. A chunk never spans two semesters or two unrelated courses.

The `metadata` JSON column attached to each chunk includes all filter dimensions so that pgvector queries can apply exact pre-filters before ANN search.

---

## Retrieval Design

### Query Intent Classification

Incoming curriculum queries are classified before retrieval:

| Intent | Example Query | Retrieval Path |
|---|---|---|
| `credit_lookup` | "How many credits is Advanced Algorithms?" | Structured SQL on `course_code` |
| `prerequisite_lookup` | "What are the prerequisites for Data Structures?" | Structured SQL on `prerequisites` |
| `elective_listing` | "List PE options in semester 7, 2021 regulation" | ElectiveGroup records, SQL |
| `syllabus_content` | "What topics are covered in Unit 3 of OS?" | Vector search over `syllabus_unit` chunks |
| `general_curriculum` | "Explain the credit distribution in semester 5" | Hybrid: SQL structure + vector for context |

Structured queries hit the relational tables directly. Only syllabus content and general/conversational queries go through vector search.

### Metadata Pre-Filtering

pgvector queries apply pre-filters using structured metadata before ANN search:

```sql
SELECT chunk_id, content, 1 - (embedding <=> $query_embedding) AS similarity
FROM curriculum_chunks
WHERE
    (metadata->>'regulation_year') = $regulation_year
    AND (metadata->>'department_code') = $department_code
    AND (metadata->>'chunk_type') IN ('syllabus_unit', 'course_summary')
ORDER BY embedding <=> $query_embedding
LIMIT 10;
```

This ensures retrieval is scoped to the user's regulation and department before semantic ranking.

---

## Data Structures

See [`docs/database-schema.md`](database-schema.md) for the complete schema. The curriculum-specific tables are `curriculum_courses` and `curriculum_chunks`.

---

## Edge Cases and Known Challenges

| Challenge | Planned Handling |
|---|---|
| PDFs with inconsistent table formatting across regulation years | Per-regulation extraction profiles; flag pages that do not parse cleanly |
| Course names spanning two lines in narrow-column tables | Multi-line cell merging during table extraction |
| Prerequisites stated in prose footnotes vs. a dedicated column | Two-pass extraction: column first, prose fallback |
| Courses that appear in multiple departments with different credit values | Fully qualified by `(course_code, regulation_year, department_code)` — no deduplication across departments |
| Scanned curriculum PDFs (image-only) | OCR fallback; structural detection quality degrades on OCR text; flagged for manual review |
| PE/NPE group numbering not consistent across departments | Group identity derived from heading text, not numbering; normalised on extraction |
