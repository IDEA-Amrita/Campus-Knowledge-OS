# Notice Intelligence Engine

> **Document Status:** Design Specification — planned for Phase 3.

This document describes the design of the Notice Intelligence Engine: how institutional notices and circulars are ingested, versioned, verified, and surfaced.

---

## Table of Contents

- [Problem Context](#problem-context)
- [Processing Pipeline](#processing-pipeline)
- [Deduplication and Revision Detection](#deduplication-and-revision-detection)
- [Metadata Extraction](#metadata-extraction)
- [Administrator Verification Workflow](#administrator-verification-workflow)
- [Personalised Notice Feed](#personalised-notice-feed)
- [Version History Model](#version-history-model)

---

## Problem Context

University notices are issued through institutional channels but reach students through fragmented paths: department email lists, notice board physical postings, portal pages, and informal forwarding. Revised notices may circulate without clear indication that an earlier version has been superseded. Deadlines are embedded in prose rather than structured calendar data, requiring students to read and re-read documents to track changes.

The Notice Intelligence Engine addresses three specific problems:

1. **Single authoritative source:** All approved notices flow through a single ingestion pipeline that becomes the canonical record.
2. **Revision tracking:** When a revised notice is uploaded, the system detects the supersession, links the two versions, and surfaces the diff to users.
3. **Deadline structuring:** Extracted dates and deadlines are presented as typed fields, not buried in prose — with human verification before they are treated as confirmed.

---

## Processing Pipeline

```mermaid
flowchart TD
    A["Administrator uploads notice PDF\n(via web UI or watched directory)"] --> B["SHA-256 Hash Check"]
    B -->|Duplicate| C["Discard — log to audit"]
    B -->|New| D["Document record created\nstatus: PENDING"]
    D --> E["PDF Type Detection"]
    E -->|Digital PDF| F["PyMuPDF Text Extraction"]
    E -->|Scanned / image PDF| G["Tesseract OCR"]
    F --> H["Text + Layout Normalisation"]
    G --> H
    H --> I["Title / Subject Extractor\nNotice heading detection"]
    H --> J["Metadata Extractor\ndates · venue · audience · deadline · action items"]
    H --> K["Revision Comparator\nSimilarity check against existing notices"]
    K -->|Likely revision| L["Supersession Candidate\nFlagged for admin review with diff"]
    K -->|Likely new notice| M["New notice record created"]
    J --> N["Extracted Actions tagged UNVERIFIED"]
    L --> O["Admin Verification Queue"]
    M --> O
    O -->|Admin approves| P["Notice status: ACTIVE\nActions status: VERIFIED"]
    O -->|Admin rejects| Q["Notice discarded — log to audit"]
    P --> R["Notice Indexer\nChunking + Embedding"]
    R --> S["pgvector Storage"]
    R --> T["PostgreSQL — notices, notice_chunks, notice_extracted_actions"]
```

---

## Deduplication and Revision Detection

### SHA-256 Deduplication

Every uploaded file is hashed before any further processing. If the hash matches an existing document record, the upload is silently discarded and an entry is written to the audit log recording:
- The timestamp.
- The uploader's identity.
- The duplicate document ID.

### Revision Detection

Revision detection operates after deduplication confirms the file is new. The comparator:

1. Extracts the notice title and subject line.
2. Queries existing notices with a title similarity score above a threshold (using trigram similarity or TF-IDF cosine similarity on title text).
3. For candidate matches, computes a structural text diff of the notice body.
4. If the structural diff shows changed date fields, changed venue information, or added/removed action items, the new notice is flagged as a likely revision.

Flagged notices enter the administrator verification queue with a side-by-side comparison view. The administrator confirms whether the new document:
- Supersedes the prior version (links them in the version chain, marks prior version inactive).
- Is an independent new notice (creates a new notice family).
- Should be discarded.

---

## Metadata Extraction

The current backend only applies text extraction and simple candidate matching. Scanned-PDF OCR is **pending**. Extracted dates are retained as unverified candidates; their order in the document is not used to infer issue, effective, or expiry dates. Candidate actions remain unverified and do not produce reminders until administrator review. These are implementation limits; the richer extraction steps below describe the target design.

Extracted fields per notice:

| Field | Extraction Method | Verification Required |
|---|---|---|
| Notice title | Heading detection (font size, position) | No |
| Issuing authority | Letterhead / footer parsing | No |
| Issue date | Date regex on first page | No |
| Deadline / event date | Date regex across full text | **Yes** |
| Target audience | Department/year/batch mentions | No |
| Venue | Location entity extraction | No |
| Required actions | Imperative sentence detection | **Yes** |

Fields marked "Yes" require administrator confirmation before they are surfaced as structured calendar data or action reminders. Until confirmed, they are tagged `deadline_verified: false`.

---

## Administrator Verification Workflow

The verification queue presents the administrator with:

1. The extracted notice metadata.
2. The full notice text.
3. For revision candidates: a side-by-side diff against the prior version, with changed dates and instructions highlighted.
4. The list of extracted action items and deadlines awaiting confirmation.

The administrator can:
- **Approve:** Notice goes active; confirmed deadlines are tagged `verified`.
- **Approve with corrections:** Administrator edits extracted fields before approval.
- **Reject:** Notice is discarded; audit log records the rejection reason.

All verification actions are timestamped and attributed to the administrator's user account in the audit log.

---

## Personalised Notice Feed

Once active, notices are served through a filtered feed. Each notice carries:

- `audience_scope`: Encoded as a set of roles, departments, and year groups.
- `effective_date`: When the notice applies.
- `expiry_date` (optional): After which the notice is archived from the active feed.

The feed API filters by the authenticated user's role, department, and year. A CSE student in Semester 5 sees notices addressed to CSE students, Semester 5 students, general student audience, and all-university notices — but not notices scoped exclusively to, say, the EEE department.

---

## Version History Model

Each notice belongs to a **notice family** — a chain of versions linked via `supersedes_id`:

```
Notice A (original)       — status: SUPERSEDED
   └── Notice B (rev 1)   — status: SUPERSEDED
          └── Notice C (rev 2) — status: ACTIVE
```

When a user queries for a notice, they receive the current active version. The full version history is accessible to administrators and is exposed via `GET /api/v1/notices/{id}/history`.

Superseded notices are retained in full for audit purposes. They are removed from the active student feed but remain queryable by administrators.
