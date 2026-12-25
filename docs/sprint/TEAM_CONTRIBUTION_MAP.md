# Team contribution map

Taken from Git history. Names are as they appear there.

| Contributor | Work | State |
|---|---|---|
| Lakshan_S | Backend: API, authentication, data model, migrations, ingestion worker, outbox, CI (PRs #3 and #4) | Kept as the foundation. Defects D1–D15 repaired in place |
| Abhishek | React interface and API client | Kept: design, navigation and screens. The single large file is now one file per screen |
| Aadhi-87 | DSpace scraper pilot (`dspace_pilot.py`, `metadata.json`, PR #1) | Open and untouched. Intended starting point for the DSpace connector |
| Aadi U R | README, documentation set, product decisions, sprint | Kept |

No branch, commit or pull request was changed or removed.

Routes keep their paths. Two behaviours changed: general discovery routes accept requests without a token, and a document the reader may not open now returns 404 instead of 401 for visitors.
