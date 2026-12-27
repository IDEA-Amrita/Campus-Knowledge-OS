# Evaluation

Measured on 26 December 2026 on a laptop, with 499 documents loaded: 332 campus pages, 152 curricula and 15 notices that wait for approval.

## Questions with known answers

The expected facts were read from the official documents by eye. `evaluation/runner.py` asks the questions and `evaluation/report.py` prints these tables.

| Question set | Passed | Half answered within | 95% within |
|---|---|---|---|
| `campus_benchmark` (teachers, holidays, electives, buses) | 14 of 14 | 0.4 s | 5.1 s |
| `curriculum_benchmark` (credits, syllabus, textbooks, prerequisites) | 60 of 60 | under 0.1 s | 3.3 s |
| `m1_benchmark` (timetables, exams, course lists, off-topic) | 43 of 43 | 0.1 s | 3.4 s |

These runs were made while the free AI allowance was available.

**After the answer changes of 26 December** the sets were run again with the allowance used up, which shows what works without a model:

| Question set | Passed |
|---|---|
| `campus_benchmark` | 14 of 14 |
| `curriculum_benchmark` | 56 of 60 |
| `m1_benchmark` | 39 of 43 |

Most of the 8 misses were "busy" messages. In two, loosely related pages were quoted for something that doesn't exist; quoting is now limited to plain campus questions. A repeat with a model available is still to be done, as is the first full run of `short_benchmark` (22 short questions such as "attendance rule").

**After the change of 27 December**, in which a language model reads every sentence the fixed rules don't fully understand and topics can be taught:

| Question set | Passed |
|---|---|
| `m1_benchmark` | 43 of 43 |
| `student_benchmark` (14 sentences as students type them) | 13 of 14 in the last full run |

The miss was a lesson that ran into its length limit. The limit was raised and the question answered correctly when asked again, but the set was not run again after that. Lessons are checked for a few words only, not for correctness: a wrong step was seen in one of them.

## Targets

The table describes the first runs.

| Measure | Target | Result | Met |
|---|---|---|---|
| Answers that cite the right document and page | at least 90% | 100 of 100 | Yes |
| Answers with a wrong or missing fact | 0% | 0 of 100 | Yes |
| Unanswerable questions not answered | at least 85% | 17 of 17 | Yes |
| "I don't know" replies that were right | at least 90% | 13 of 13 | Yes |
| Curriculum questions, share that is unanswerable | at least 50, 15% | 60, 17% | Yes |
| Courses read correctly from the CSE 2023 handbook | 100% | See below | All but one misprint |
| Documents shown to someone who may not see them | 0 | 0 in the access tests | Yes |
| Notice ready to be checked after it is added | under 60 s | Median 18 s, longest 56 s, over 15 notices | Yes |
| Changed notices recognised | 100% | 20 of 20 cases | Yes |
| Question papers, DBMS and DSA | 3 years, 2 branches | No real papers loaded yet | **No** |

**Courses.** The scheme tables of the handbook were read a second time by another method and compared with the stored records:

- All 206 course codes were found.
- All 195 rows that print hours and credits match.
- All 46 courses with a fixed semester are in the right one.
- One name can't be settled. The handbook prints the code `22AVP218` for both "Yoga Therapy and Lessons" and "Insights into Indian Classical Music". Only the second is stored.

The course type (core, professional elective, open elective) wasn't part of this comparison.

**Access.** The tests sign in with every role and try to reach documents of other departments through search, chat, page pictures, notices, question papers and other people's conversations.

**Smoke test, 27 December.** Questions were made at random from the stored records (credits, hours, syllabus, semesters, timetables, labs, teachers, exam dates), and the answers of the exact lookups were compared with those records. The last two runs asked 847 questions. None got a wrong fact. In 5 the assistant asked which of two teachers with like names was meant, 3 asked for the degree, 4 found no syllabus, 1 phrase that is no person's name was read as a course, and 45 were left to the language model. About 240 more in students' own words checked which step takes each question and what the exact lookups reply. About 90 went through the whole app, follow-ups included, before the free AI allowance of the day was used up, so written answers were tested less than exact ones. The faults that were found and corrected are in the tests.

## Automated tests

705 passed. 3 were skipped because Tesseract isn't installed on the laptop; it is installed in CI. `tests/integration/test_end_to_end.py` follows one curriculum, one notice and one question paper from upload to answer, and checks that a student of another department gets none of them. The language model is replaced in the tests.

## What these numbers don't show

- 117 questions are a small sample, and the system was improved while using them. New kinds of questions will do worse.
- The free AI services allow a limited number of answers a day. When that was used up on 25 December, 7 of the 43 general questions failed: most with a "busy" message, the rest with a labelled quotation in place of a written answer.
- Question papers were tested with made-up papers only. The real ones can be reached only from the campus network.
- The notice times are for one notice after another, on one laptop. No load test was done.
