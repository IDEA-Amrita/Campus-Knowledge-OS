# Product requirements and acceptance

Requirements come from the product vision document. Status as of 25 December 2026.
**Done** means built, tested and tried in the running app. **Partial** says what is missing. **Blocked** needs something from outside the team.

## Feature acceptance

| Requirement | Status | Evidence | Remaining |
|---|---|---|---|
| Students search without an account | Done | `test_sources.py`, browser check on desktop and phone sizes | Class timetables are open too; a personal timetable needs sign-in |
| Sign-in only for contributors and administrators | Done | Visitors get 401 on every admin route | Student accounts still exist for material limited to a department |
| Restricted material never leaks | Done | 23 private files and their pages: 0 opened by a visitor or by a student of another department | |
| Course facts: credits, L-T-P-C, semester, prerequisites, syllabus, electives | Done | 58 rows compared by eye with the published pages, 0 differences in code, semester, L-T-P or credits | Values stay marked "awaiting review" until an administrator checks them |
| Every answer shows its source and page | Done | Citation opens the page image and links to the original site | |
| Refuse when there is no evidence | Done | 6 of 6 unanswerable questions refused (`scripts/evaluate.py`) | |
| Written answers from evidence (Gemini) | Done | 7 of 7 campus questions answered live with the right source | Depends on the provider's quota |
| Meaning-based search | Partial | Storage, ranking and fallback tested; live vectors created | 781 of 49,623 passages have vectors; the free tier adds 1,000 a day |
| Notices: candidates, review, publish, withdraw, replace, history | Done | Domain tests and browser check | |
| Verified deadlines reach the calendar | Done | Domain tests | |
| Question papers: questions, marks, year, subject, search | Partial | Works on synthetic papers, including a scan | No real papers yet, so accuracy on real layouts is unknown |
| Scanned documents | Done | 6 of 16 real circulars needed OCR and were read | |
| Source connectors with provenance, change detection, retry, on/off | Done | `test_sources.py`, live run | Daily sync is tested in code and off by default |
| Class timetables | Done | 2,940 classes from 118 published files, browser check | Three BA BMM grids are text only |
| Exam schedules and academic calendars | Done | Dates checked against the originals for both B.Tech 2024 schedules; every calendar day carries a full date | The university calendar circular waits for approval |
| Campus guide | Kept | Team's existing feature, repaired where broken | |

## Where the project differed from the vision

| Vision | What the project did | Now |
|---|---|---|
| No login for general discovery | Every screen required one | Public material is open; everything else stays closed |
| Institutional sources first | Upload was the only way in | Intranet connector built and run |
| Gemini first | OpenAI-compatible client only | Gemini adapter added, the old one kept |
| Manual contribution comes last | Upload and admin import already existed | Kept as administrator tools, not extended |
| Campus infrastructure comes later | A campus guide already existed | Kept, not extended |
