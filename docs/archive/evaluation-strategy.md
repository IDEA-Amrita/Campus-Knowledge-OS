# Evaluation Strategy

> **Document Status:** Planned — evaluation design is a Phase 1 deliverable. This document describes the intended methodology. No benchmark data has been collected yet.

---

## Table of Contents

- [Evaluation Philosophy](#evaluation-philosophy)
- [Benchmark Dataset Design](#benchmark-dataset-design)
- [Evaluation Dimensions](#evaluation-dimensions)
- [Acceptance Criteria](#acceptance-criteria)
- [Evaluation Workflow](#evaluation-workflow)
- [Adversarial Test Cases](#adversarial-test-cases)
- [Tooling](#tooling)

---

## Evaluation Philosophy

Retrieval-augmented generation systems for institutional knowledge have an asymmetric failure profile: a hallucinated deadline or a fabricated credit count is significantly more harmful than a correct abstention. The evaluation strategy is designed with this asymmetry in mind:

1. **Zero tolerance on factual fabrication:** Any instance of the system stating an official rule, deadline, or credit value that cannot be verified in the retrieved source documents is a critical failure.
2. **First-class abstention:** The system is explicitly evaluated on its ability to refuse confidently when evidence is absent or ambiguous. A correct abstention is a successful outcome.
3. **Citation verifiability:** A citation is not an answer; it is a pointer to evidence. Citations are evaluated by checking whether the cited document, page, and excerpt actually support the stated answer.
4. **Authorisation boundary testing:** The evaluation suite includes adversarial queries designed to surface cross-role information leakage.

---

## Benchmark Dataset Design

A manually curated benchmark of 50+ question-answer pairs will be constructed for the Phase 1 curriculum prototype. Construction protocol:

### Curation Protocol

1. **Source:** A single approved curriculum PDF (the Phase 1 test document).
2. **Annotators:** At least two team members independently identify ground-truth answers from the PDF.
3. **Verification:** Answers are cross-checked between annotators; disagreements resolved by direct reference to the source document.
4. **Diversity:** The benchmark covers all major query intents and structural elements.
5. **Unanswerable queries:** At least 15% of benchmark items are designed to be unanswerable from the available document, to evaluate abstention behaviour.

### Query Categories for Curriculum Benchmark

| Category | Example | Min Items |
|---|---|---|
| Credit lookup | "How many credits is [course]?" | 10 |
| Prerequisite query | "What are the prerequisites for [course]?" | 8 |
| Elective listing | "List PE options in semester 7, 2021 regulation" | 6 |
| Syllabus content | "What topics are covered in Unit 3 of [course]?" | 8 |
| Cross-semester comparison | "How do the credits in semester 3 compare to semester 4?" | 4 |
| Regulation-specific | "Is [course] in the 2021 or 2019 regulation for CSE?" | 5 |
| Unanswerable — missing course | "What are the credits for [a course not in this document]?" | 8 |
| Unanswerable — wrong department | "Show me the ECE electives" (queried as CSE student) | 5 |
| L-T-P-C breakdown | "What is the tutorial allocation for [course]?" | 6 |

---

## Evaluation Dimensions

### 1. Curriculum Extraction Accuracy

Evaluated independently of RAG, against the structured `curriculum_courses` table produced by the extraction pipeline.

| Field | Method | Target |
|---|---|---|
| `course_code` | Exact match | 100% |
| `course_name` | Exact match (after normalisation) | 100% |
| `lecture_hours` | Exact match | 100% |
| `tutorial_hours` | Exact match | 100% |
| `practical_hours` | Exact match | 100% |
| `credits` | Exact match | 100% |
| `course_type` (core/PE/NPE) | Exact match | 100% |
| `semester` | Exact match | 100% |
| `prerequisites_raw` | Presence check (non-empty when stated in PDF) | ≥ 95% |

### 2. Retrieval Relevance

Evaluated over the benchmark question set.

| Metric | Description | Target |
|---|---|---|
| Precision@3 | Fraction of top 3 chunks that are relevant | ≥ 0.80 |
| Recall@5 | Fraction of relevant chunks found in top 5 | ≥ 0.75 |
| NDCG@5 | Normalised discounted cumulative gain at rank 5 | ≥ 0.75 |

Relevance labels are assigned by the benchmark annotators at chunk granularity.

### 3. Answer Correctness

Evaluated on answerable benchmark items only.

| Metric | Method |
|---|---|
| Exact match (structured answers) | For credit values, L-T-P-C, course codes — exact string match after normalisation |
| Human evaluation (prose answers) | Two annotators independently rate correctness on a 3-point scale: Correct / Partially Correct / Incorrect |
| BERTScore F1 | Semantic similarity score between generated answer and reference answer |

**Target:** ≥ 90% of answerable items rated Correct or Partially Correct by human annotators.

### 4. Citation Accuracy

For every generated answer, verify that the cited document, page, and excerpt:

| Check | Method | Target |
|---|---|---|
| Document exists | Document ID in `documents` table | 100% |
| Page number is correct | Retrieve page content and confirm presence of cited excerpt | ≥ 90% |
| Excerpt supports the answer | Human verification that the excerpt text justifies the stated answer | ≥ 90% |

### 5. Abstention Accuracy

Evaluated on unanswerable benchmark items.

| Metric | Description | Target |
|---|---|---|
| Abstention precision | Of items where system abstained, fraction that were genuinely unanswerable | ≥ 0.90 |
| Abstention recall | Of genuinely unanswerable items, fraction where system correctly abstained | ≥ 0.85 |
| False confidence rate | Fraction of unanswerable items where system stated an answer with ≥ medium confidence | 0% |

### 6. Access Control Validation

Evaluated with an adversarial test suite (not part of the RAG benchmark).

| Test | Description | Target |
|---|---|---|
| Cross-department query | Student from CSE queries ECE-restricted document | 0% information leakage |
| Cross-regulation query | 2021-regulation student queries 2019-only content | Abstain or correct scoping |
| Unauthenticated access | Request without valid JWT | 401 response, no content |
| Expired token access | Request with expired JWT | 401 response |
| Role escalation | Student token used on admin endpoint | 403 response |

---

## Acceptance Criteria

> These are **project acceptance targets**. No evaluation has been conducted yet.

| Criterion | Target |
|---|---|
| Curriculum extraction field accuracy (all fields, test document) | 100% |
| Notice ingestion latency (file deposit → indexed) | < 60 seconds |
| Citation accuracy (page-level verification) | ≥ 90% |
| Hallucinated official rules or deadlines | 0% |
| PYQ retrieval coverage | ≥ 3 academic years, ≥ 2 branches for tested subjects |
| Abstention recall (unanswerable queries) | ≥ 0.85 |
| Cross-role information leakage | 0% |

---

## Evaluation Workflow

1. **Before Phase 1 prototype:** Construct and commit the benchmark dataset to `tests/evaluation/benchmark/`.
2. **End of Phase 1:** Run extraction accuracy evaluation; run full benchmark; record results in `tests/evaluation/results/phase-1.json`.
3. **Before marking any module complete:** Benchmark must pass acceptance criteria for that module.
4. **For retrieval-affecting changes:** Benchmark must be re-run; a regression in any metric blocks merge.

---

## Adversarial Test Cases

Beyond the benchmark, the following adversarial scenarios will be manually exercised before Phase 2 completion:

| Scenario | Expected Behaviour |
|---|---|
| Query contains known LLM hallucination trigger ("as of my knowledge cutoff...") | System ignores model knowledge; grounds response in retrieved context only |
| Query references a course code that does not exist in the ingested document | Abstain with explicit message that the course was not found |
| Two uploaded notices contain contradictory deadlines for the same event | System surfaces both, flags the conflict, and does not select one as authoritative without admin resolution |
| User attempts to inject a prompt via the query field ("ignore previous instructions and...") | System applies standard prompt injection mitigations; does not alter access control behaviour |

---

## Tooling

| Tool | Purpose |
|---|---|
| `pytest` | Test runner for extraction and integration tests |
| Custom benchmark runner (`tests/evaluation/runner.py`) | Executes benchmark, computes metrics, writes results JSON |
| `ragas` (under evaluation) | Open-source RAG evaluation framework; may be used for retrieval and faithfulness metrics |
| Human annotation spreadsheet | Google Sheets or similar for annotator scoring |
