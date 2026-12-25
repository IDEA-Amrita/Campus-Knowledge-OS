# Implementation status (25 December 2026)

Branch `sprint/release-candidate`, based on `d4be778`. Nothing is committed or pushed.

| Area | Status |
|---|---|
| Baseline defects D1–D15 | Fixed, with tests |
| Backend tests | 115 (`backend/scripts/run_tests.py`), run with the same restricted database role as the app. Three need Tesseract and are run in the container image |
| Real-data questions | 28 of 28 passed (`backend/scripts/evaluate.py`): 12 course facts, 10 campus questions, 6 that must be refused |
| Migrations | Head is `20261225_0011`. Empty, legacy and downgrade checks passed |
| Frontend | Type check and build pass; visitor, student and administrator screens checked in Chrome; phone width has no sideways scrolling |
| Docker | Full stack builds and runs with `--profile app` |
| Intranet source | Working on live data: 503 files and pages imported, see `DATA_SOURCE_INVENTORY.md` |
| Written answers (Gemini) | Working live, with citations |
| Meaning-based search | Working, but only 781 of 49,623 passages have vectors. The free tier allows 1,000 a day |

Defects found after the baseline, also fixed:

- Withdrawing or failing a document through the status route always returned 500.
- Documents meant for all departments were hidden from every student.
- Line endings broke the database container on Windows.
- The queue's default 3-minute limit would have stopped long documents.
- The site stayed on 502 after the API container was replaced.
- The same job could be queued several times.
- Reprocessing left old course rows behind. The app role may not delete courses, so a narrow database function now removes only unreviewed rows of that document.
- Curricula with other layouts (side-by-side semesters, credits-only tables, joined cells) lost or merged courses.
- Shaded cells and dim photos hid rows in exam schedules.
- Timetable questions were answered by word search although the classes are stored as records. They now come from the records, as do B.Tech exam dates.
- Student shorthand was not understood ("cseb", "4th sem", "daa", lower-case programme codes).
- Answers built from long schedules could list only some of the dates.
- Screens narrower than 385 pixels scrolled sideways.
- Tables were split into hundreds of tiny passages (1,407 for a 13-page calendar, now 27).

Not verified:

- The updated CI workflow on GitHub (nothing pushed).
- Question-paper reading on real papers.
- Automatic daily sync over a real day.
- Load with many users at once.

Next steps are in `TEAM_HANDOFF.md`.
