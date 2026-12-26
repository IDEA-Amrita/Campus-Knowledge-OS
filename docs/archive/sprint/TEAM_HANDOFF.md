# Team handoff

## Run it

Needs Docker. Copy `.env.example` to `.env` and set your own secrets.

```
docker compose --profile app up -d --build --wait
```

The site is at http://127.0.0.1:5173. For demo accounts and made-up sample documents, run `load_demo.py` from `backend/`. It needs the same database settings as the API and prints the accounts.

```
python scripts/load_demo.py       # demo accounts and labelled sample documents
python scripts/run_tests.py       # all tests; needs a disposable database and Redis
python scripts/evaluate.py        # real-data questions; sync the intranet source and import CSE 2019 and CSE 2023 first
```

Never run the tests against the demo or a shared database.

## Five-minute demo

1. Without signing in, ask "What are the prerequisites of 19CSE213?" and open the cited page.
2. Ask "What is the capital of Japan?" and see it refuse.
3. As platform administrator, open **Sources**: the live intranet list and one-click import.
4. Open **Notice review**, tick a checked deadline and approve. It appears for its audience and in the calendar.
5. In **Document library**, withdraw a document and see it leave the answers. "Process again" brings it back.

## Known limitations

- Without an AI key, or when its quota is used up, open-ended questions return sources to read, not written answers.
- The free Gemini tier makes 1,000 vectors a day. Passages without one are found by keyword only, so a paraphrase can miss. At that rate the curricula would take weeks; a paid tier removes the limit.
- A few course rows are not read: 2 of 209 codes in CSE 2023 and 5 in CSE 2019 were skipped, including prerequisite-only mentions.
- Curricula other than CSE 2019 and 2023 were checked by course counts and samples, not row by row. Some M.Sc. tables are too irregular to give a semester, so it is left blank.
- MINOR-IOT and three BA BMM timetables are searchable as text only.
- One photographed seating plan is only partly readable. Text read from photos tells the reader to check the original.
- Scanned pages can contain misread codes or headings.
- Where a curriculum prints a placeholder such as `23CSEXXX`, the answer repeats it.
- Visitors get 20 questions a minute per network address. Campus Wi-Fi may share one address, so raise `VISITOR_QUESTIONS_PER_MINUTE` before a campus-wide launch.
- English only.
- Timetable weekday numbers start at Sunday = 0.

## Risks and dependencies

| Risk | Who can resolve it |
|---|---|
| Permission to republish public intranet documents | Project leadership with the university |
| AUMS access | University IT |
| DSpace network access and permission | Library or IT |
| Gemini paid tier, cost limit and data policy | Project leadership |

## Decisions made

- Exact course questions are answered from records, not by AI.
- Circulars never publish themselves. Curricula, timetables, exam schedules and campus pages are public once imported; course facts are marked as awaiting review.
- Only a platform administrator can make something public.
- The made-up curriculum is off by default because it conflicts with the real one.

## Next

1. Review the 16 waiting circulars. One is the university's academic calendar, which visitors cannot see until it is approved.
2. Decide on the paid Gemini tier, or let vectors fill in daily.
3. Decide on the files left out (see `DATA_SOURCE_INVENTORY.md`).
4. Run the DSpace pilot from campus using PR #1.
5. Add AUMS data from a manual export.
6. Start Outlook only after AUMS and DSpace access are settled.
