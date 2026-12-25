# PYQ Intelligence Engine

> **Document Status:** Design Specification — planned for Phase 5.

This document describes the design of the PYQ (Previous-Year Question Paper) Intelligence Engine: how question papers are ingested, segmented, tagged, and retrieved.

**Current implementation limits:** basic digital-PDF text extraction and question-boundary parsing exist. Scanned-PDF OCR, advanced table/layout extraction, and robust nested sub-question reconstruction are pending; the pipeline below is the target design.

---

## Table of Contents

- [Problem Context](#problem-context)
- [Processing Pipeline](#processing-pipeline)
- [Question Boundary Detection](#question-boundary-detection)
- [Multi-Attribute Tagging](#multi-attribute-tagging)
- [Retrieval Design](#retrieval-design)
- [Source Reference System](#source-reference-system)
- [Edge Cases and Known Challenges](#edge-cases-and-known-challenges)

---

## Problem Context

Previous-year question papers are stored as department-wise PDF archives. The only way students currently find relevant questions is to open individual PDFs and manually scan pages. There is no cross-year, cross-branch question index. A student revising a specific topic cannot retrieve all questions on that topic from across five years and multiple branches in a single query.

The PYQ Intelligence Engine exists to build this index — at the individual question level, not the page level.

---

## Processing Pipeline

```mermaid
flowchart TD
    A["PYQ PDF\ndept · year · exam type"] --> B["PDF Type Detection"]
    B -->|Digital PDF| C["PyMuPDF Text + Layout Extraction"]
    B -->|Scanned PDF| D["Tesseract OCR\nPage-by-page image extraction"]
    C --> E["Question Boundary Detector\nQ1(a)(i) pattern parser"]
    D --> E
    E --> F["QuestionNode Tree\nquestion · sub_question · text · marks · page · bbox"]
    F --> G["Multi-Attribute Tagger\nsubject · topic · unit · branch · year · exam_type"]
    G --> H["Embedding Generator\nPer-question embeddings"]
    H --> I["pgvector Storage\nQuestion embeddings"]
    G --> J["PostgreSQL\npyq_papers · pyq_questions"]
    E --> K["Source Reference Extractor\nPDF page + bounding box"]
    K --> J
```

---

## Question Boundary Detection

The boundary detector is the core algorithmic challenge in PYQ processing. It must reliably identify individual questions and sub-questions in diverse paper layouts.

### Pattern Recognition

University question papers follow recognisable structural conventions:

| Pattern | Examples | Level |
|---|---|---|
| Numbered questions | `1.`, `Q1`, `Question 1`, `1)` | Top-level question |
| Lettered sub-questions | `(a)`, `a.`, `a)`, `(i)` | Sub-question |
| Roman numeral sub-sub-questions | `(i)`, `i.`, `(ii)` | Nested sub-question |
| Marks annotation | `[8M]`, `(8 marks)`, `[CO1][BT2]` | Marks and outcome tags |
| Or-separator | `OR`, `(OR)` between questions | Alternative question |

The detector constructs a `QuestionNode` tree:

```python
@dataclass
class QuestionNode:
    question_number: str        # e.g., "1", "Q2"
    sub_question: str           # e.g., "a", "b(i)"
    question_text: str          # cleaned text of the question
    marks: int                  # allocated marks (0 if not parseable)
    page_number: int            # source PDF page (1-indexed)
    bbox: dict                  # {"x0": float, "y0": float, "x1": float, "y1": float}
    children: List[QuestionNode]
    is_or_alternative: bool
```

### Boundary Heuristics

1. A new top-level question boundary is detected when a line begins with a question marker at the start of a text block with appropriate font size or indentation.
2. Sub-question boundaries follow the same logic at the next nesting level.
3. Marks annotations at the end of a question (or sub-question) are stripped from the question text and stored in the `marks` field.
4. "OR" separators create sibling `QuestionNode` objects at the same level, tagged `is_or_alternative: True`.

The boundary detector is designed to be tunable: thresholds and pattern sets are configurable per institution or paper format, anticipating variation across departments and years.

---

## Multi-Attribute Tagging

After boundary detection, each `QuestionNode` is tagged with:

| Attribute | Source | Method |
|---|---|---|
| `subject_code` | Paper filename / directory structure | Structural metadata |
| `branch` | Paper filename / directory structure | Structural metadata |
| `academic_year` | Paper filename | Structural metadata |
| `exam_type` | Paper filename / header detection | Pattern matching |
| `semester` | Paper filename / header | Pattern matching |
| `topic_tag` | Question text + curriculum syllabus | Semantic matching against `curriculum_chunks` |
| `unit_number` | Question text + curriculum syllabus | Semantic matching against unit headings |
| `marks` | Extracted from marks annotation | Rule-based extraction |

**Topic tagging:** Each question is embedded and compared against syllabus unit chunks from the curriculum engine. The closest matching unit heading determines the `topic_tag` and `unit_number`. This creates a live link between PYQ questions and the curriculum structure.

---

## Retrieval Design

### Query Types

| Query | Example | Retrieval Path |
|---|---|---|
| Topic-based retrieval | "Questions on dynamic programming from last 5 years" | Vector search over question embeddings, filtered by `subject_code` and `academic_year` range |
| Cross-branch retrieval | "What do CSE and IT ask about OS scheduling?" | Vector search, no branch filter — results carry branch provenance |
| Unit-based retrieval | "Questions from Unit 4 of DBMS, 2023 and 2024" | Structured filter on `unit_number` + `academic_year`, then semantic ranking |
| Marks-weighted retrieval | "12-mark questions on Bayesian networks" | Filter on `marks` ≥ 12, then semantic ranking |
| Exam-type retrieval | "End-semester questions on compiler design" | Filter on `exam_type = 'end_semester'` + semantic |

### Cross-Branch Aggregation

Questions from multiple branches are retrieved and presented with explicit provenance:

```json
{
  "query": "questions on memory management",
  "results": [
    {
      "question_text": "Explain the working of the buddy system for memory allocation. [10M]",
      "subject": "Operating Systems",
      "branch": "CSE",
      "academic_year": 2023,
      "exam_type": "end_semester",
      "marks": 10,
      "unit": 3,
      "source_reference": {
        "document_name": "CSE-OS-End-Sem-2023.pdf",
        "page": 2,
        "bbox": {"x0": 72, "y0": 310, "x1": 540, "y1": 380}
      }
    }
  ]
}
```

---

## Source Reference System

Every retrieved question carries a reference to its exact location in the source PDF:

- **Document name and ID:** Links to the ingested document record.
- **Page number:** 1-indexed page within the PDF.
- **Bounding box:** Pixel coordinates of the question text region on that page.

The UI can use this reference to render the original PDF page region alongside the extracted question text — showing the student exactly where the question appears in the original paper.

---

## Edge Cases and Known Challenges

| Challenge | Planned Handling |
|---|---|
| Inconsistent numbering styles across departments | Multiple pattern variants registered in boundary detector; configurable per department |
| Questions spanning multiple pages | Page-break detection; question text assembled across pages |
| Handwritten or low-quality scans | OCR quality flagging; low-confidence extractions marked for review |
| Multi-part questions where parts are on different pages | Tree assembly handles cross-page sub-question continuation |
| Questions with mathematical notation, diagrams, or circuit drawings | Text extracted; diagrams noted as `[diagram]` placeholder; image region bbox preserved |
| Subject codes not matching curriculum records | Soft-link attempted; unmatched questions stored without `topic_tag` |
