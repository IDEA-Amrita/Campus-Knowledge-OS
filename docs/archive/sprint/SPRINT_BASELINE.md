# Sprint baseline (24 December 2026)

Baseline commit: `d4be778` (`origin/dev`, merge of PR #4). Work branch: `sprint/release-candidate`, local only.
`main` holds documentation only; `feature/gemini-ai` had no commits of its own and predates PR #4.
Open PR: #1 (`feat/dspace-scraper`, three standalone files, not integrated).

## Checks run on the untouched baseline

| Check | Result |
|---|---|
| Alembic upgrade, empty PostgreSQL 16 + pgvector | Pass, head `20261223_0005` |
| Alembic upgrade, SQL-bootstrapped legacy database | Pass, rows preserved |
| Backend `unittest` suite | 25 passed |
| Frontend `tsc -b && vite build` | Pass, `npm audit` 0 vulnerabilities |

## Defects reproduced against the running baseline

| ID | Priority | Defect | Evidence |
|---|---|---|---|
| D1 | P0 | The recovery loop marks a healthy document `failed` every two seconds if any earlier job was `RETRY_EXHAUSTED` | `workers/recovery.py`, `dispatch_once` |
| D2 | P1 | `POST /admin/documents/{id}/notice` always returns 500 (`EXCLUDED.supersedes` is not a column) | `api/v1/data.py`, `import_notice` |
| D3 | P1 | Approving a notice with a corrected date returns 500 (string passed to a `date` column) | `verify_notice` |
| D4 | P1 | Two action lines differing only in case or spacing fail the whole notice ingestion | `workers/ingestion.py` |
| D5 | P1 | Curriculum uploads never create course records | `workers/ingestion.py` |
| D6 | P1 | Lexical search needs every query word to match, so natural questions return nothing | `search`, `pyq_search` |
| D7 | P1 | No endpoint serves an original document or page, so citations cannot be checked | API surface |
| D8 | P1 | No Gemini integration; only an OpenAI-compatible client | `services/ai.py` |
| D9 | P1 | A query-embedding failure turns search into a 502 instead of falling back to lexical search | `search`, `pyq_search` |
| D10 | P1 | No login throttling | `api/v1/auth.py` |
| D11 | P1 | Notices awaiting review cannot be listed, so verification needs a raw notice ID | API and UI |
| D12 | P2 | Campus information with validity dates returns 500 | `upsert_campus_info` |
| D13 | P2 | `module=auto` applies curriculum metadata scope to notices and PYQs | `search` |
| D14 | P2 | Uploads from the UI send empty metadata, so PYQ subject, year and branch are always blank | `App.tsx` |
| D15 | P2 | No readiness endpoint for Redis, worker and provider state | `main.py` |
