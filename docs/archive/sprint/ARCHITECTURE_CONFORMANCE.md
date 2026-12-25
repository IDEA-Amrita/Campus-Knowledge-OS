# Architecture conformance

| Principle | Status | Where |
|---|---|---|
| Modular monolith (FastAPI, PostgreSQL, Redis/RQ, React) | Kept | No new services or frameworks |
| Isolated source connectors | Conforms | `app/connectors/`, `app/workers/sources.py` |
| One way to register a document | Conforms | `services/registration.py`, used by upload and connectors |
| Access rules applied before ranking | Conforms | `services/access.py` supplies the filter to both keyword and vector queries |
| Typed facts for exact questions, passages for the rest | Conforms | `services/course_facts.py`, `services/timetable_facts.py`, `services/exam_facts.py`, `services/retrieval.py` |
| Citations checked against the retrieved evidence | Conforms | `_authorized_citations` |
| One embedding model per search | Conforms | Each vector stores its model; other models are ignored |
| Replaceable AI provider | Conforms | `services/ai.py` (Gemini, or OpenAI-compatible) |
| Durable, retryable ingestion | Conforms | Outbox, recovery loop, 14-minute job limit |

## Flow

```
Intranet connector ─┐
Admin upload ───────┴─> register ─> outbox ─> worker: text/OCR ─> parse ─> passages (+ vectors)
                                                                   ├─> course records (awaiting review)
                                                                   ├─> notice candidates (hidden until approved)
                                                                   └─> question records
Question ─> access rules ─> exact course records, else keyword + vector search ─> cited answer or refusal
```

## Database changes

| Migration | Adds |
|---|---|
| `20261224_0006` | Notice and course review state, syllabus units, prerequisite page |
| `20261225_0007` | `sources`, `source_items`; repairs documents that were meant for all departments but hidden from everyone |
| `20261225_0008` | Room for full elective group names |
| `20261225_0009` | Source categories |
| `20261225_0010` | Stored search text, so keyword search stays fast |
| `20261225_0011` | A function that removes a reprocessed document's outdated, unreviewed courses |

All were applied to an empty and a legacy database, with the legacy rows preserved. Downgrade and re-upgrade were checked on the legacy one.
