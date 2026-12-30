# Evaluation

Measured on a laptop between 26 and 31 December 2026. The latest runs had 3,928 documents loaded: 334 campus pages, 152 curricula, 16 notices and 3,426 question papers of the campus archive.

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

**On 29 December**, with the whole archive loaded and past questions answered without a language model where the records are enough:

| Question set | Passed |
|---|---|
| `campus_benchmark` | 14 of 14 |
| `curriculum_benchmark` | 60 of 60 |
| `m1_benchmark` | 43 of 43 |
| `place_benchmark` (where things are) | 14 of 14 |
| `pyq_benchmark` (past questions) | 20 of 20 |
| `student_benchmark` | 14 of 14 |
| `short_benchmark` | 24 of 25 |

Five questions failed on the way, for four faults, which were corrected before these runs: a named course code didn't lead, a unit was ignored next to the marks, a lesson and a topic were taken for a list of what is asked most, and made-up examples were given for a year without papers. One expected answer was widened, because SQL is asked more often than transactions now that all papers are loaded. The miss in `short_benchmark` is "is computer networks hard": the reply says that the documents don't state it, but it is written as an answer and not as a refusal.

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
| Question papers, DBMS and DSA | 3 years, 2 branches | 7 years, 5 branches | Yes |
| Questions about real papers, checked by eye against the originals | | 20 of 20 | |

**Courses.** The scheme tables of the handbook were read a second time by another method and compared with the stored records:

- All 206 course codes were found.
- All 195 rows that print hours and credits match.
- All 46 courses with a fixed semester are in the right one.
- One name can't be settled. The handbook prints the code `22AVP218` for both "Yoga Therapy and Lessons" and "Insights into Indian Classical Music". Only the second is stored.

The course type (core, professional elective, open elective) wasn't part of this comparison.

**Access.** The tests sign in with every role and try to reach documents of other departments through search, chat, page pictures, notices, question papers and other people's conversations.

**Smoke test, 27 December.** Questions were made at random from the stored records (credits, hours, syllabus, semesters, timetables, labs, teachers, exam dates), and the answers of the exact lookups were compared with those records. The last two runs asked 847 questions. None got a wrong fact. In 5 the assistant asked which of two teachers with like names was meant, 3 asked for the degree, 4 found no syllabus, 1 phrase that is no person's name was read as a course, and 45 were left to the language model. About 240 more in students' own words checked which step takes each question and what the exact lookups reply. About 90 went through the whole app, follow-ups included, before the free AI allowance of the day was used up, so written answers were tested less than exact ones. The faults that were found and corrected are in the tests.

**Smoke test, 29 December.** Two new sets of 830 questions made from the records, now also about past questions, places, walking, the shuttle, food, classes, events and notices, got no wrong fact. 32 were left to the language model, 3 were answered with "not found" and 4 asked which one was meant. One of the "not found" replies was a fault (a course name lost its last letter) and was corrected. In plain requests for past questions (by unit, marks, topic, year), the share that needs a language model fell from about two thirds to almost none.

**Test of 30 and 31 December.** This one was about how students really write: typing mistakes, missing words, single words, short follow-ups, two questions in one message, and comparisons.

- 3,273 questions in 125 sets and about 85 conversations were asked with every language model switched off. 31 questions (1%) were left to a model; the records answered the rest.
- 640 of the questions have an expected answer. In the last run 53 missed it: 52 because the date had changed at midnight or the expected text was out of date, and one was a real mistake ("when is Pongal" found the breakfast dish). It was corrected.
- New and changed answers were read by eye. Among the mistakes that were found and corrected: class advisors of one section given for all sections, the e-mail addresses of two advisors with the same surname swapped, a holiday missing in the answers to teachers, and follow-ups that lost what was asked before.
- All 152 curricula were read again and compared with the version before. 115 courses were added and 136 semesters corrected, most of them in B.Sc. Physics and the two MSW curricula, whose tables are unusual. Credits were wrong for 8 courses, for example 12 in place of 3.
- What the language models write was hardly tested in these two days, because their free allowance is small.

## Automated tests

1,324 passed. 3 were skipped because Tesseract isn't installed on the laptop; it is installed in CI. `tests/integration/test_end_to_end.py` follows one curriculum, one notice and one question paper from upload to answer, and checks that a student of another department gets none of them. The language model is replaced in the tests.

## What these numbers don't show

- 190 questions are a small sample, and the system was improved while using them. New kinds of questions will do worse.
- The free AI services allow a limited number of answers a day. When that was used up on 25 December, 7 of the 43 general questions failed: most with a "busy" message, the rest with a labelled quotation in place of a written answer.
- In 3,031 of the 3,333 question papers that print a maximum (91%), the marks that were read add up to it. In the others a mark or a question is wrong or missing. Formulas that are pictures are lost from the text, so the printed question is one click away. 4 papers could not be read at all.
- The 20 questions about papers were also used to find faults, and all of them are on DBMS or data structures.
- The notice times are for one notice after another, on one laptop. No load test was done.
