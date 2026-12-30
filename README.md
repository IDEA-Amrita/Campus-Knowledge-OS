# Campus Knowledge OS

An assistant for Amrita Vishwa Vidyapeetham, Coimbatore. It answers questions about courses, notices, question papers, timetables and campus life from approved university documents, and shows the page each answer came from.

Developed under IDEA (Innovative Design, Engineering and Applications).

## Status

| Milestone | What it adds | Status |
|---|---|---|
| M0 | Accounts, access rules, database, app layout | Done |
| M1 | Document upload, curriculum and campus answers, chat with memory | Done |
| M2 | Curriculum accuracy and a 60-question evaluation | Done |
| M3 | Notices with administrator review | Done |
| M4 | Question papers, timetable pages, teacher hours and the academic calendar | Done |
| M5 | End-to-end tests, evaluation report, production setup and account management | In review |

## Run it

You need Docker.

1. Copy `.env.example` to `.env` and set `JWT_SECRET_KEY`. Add a free [Google AI Studio](https://aistudio.google.com) key as `GEMINI_API_KEY` and a free [Groq](https://console.groq.com) key as `GROQ_API_KEY`. [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/) also has a free daily allowance: set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`. A local [Ollama](https://ollama.com) model can stand in when both are out: set `LLM_BASE_URL` and `LLM_LOCAL_MODEL`. Without a graphics card, expect 30 to 60 seconds for an answer. One is enough, but free services are often busy and each covers for the other.
2. Start everything:
   ```
   docker compose up -d --build --wait
   ```
3. Add the development accounts:
   ```
   docker compose exec backend python scripts/seed.py
   ```
4. Open http://localhost:3000. The sign-in page lists the accounts.

The API is at http://localhost:8000, with its reference at http://localhost:8000/docs.

[docs/DEMO.md](docs/DEMO.md) is a short tour. To run it on a server with HTTPS, backups and real accounts, follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Add documents

Administrators add PDFs on the Documents page. To add many at once, list them in a file and run:

```
cd backend
uv run python scripts/ingest_cli.py --manifest ../data/import/manifest.jsonl
```

`scripts/ingest_cli.py --help` describes the format. The worker reads them in the background. The first run downloads the search model (about 110 MB). Files that list student roll numbers are refused.

## Notices

Add a circular on the Documents page, or drop the file into `data/inbox/notices/`. PDFs, scans and photos work. The worker reads the title, dates, venue and audience, usually within 15 seconds, and moves the file to `processed/` (or `refused/`, when it can't be read).

Notices go live as soon as they are read: circulars of the campus intranet, because the college checked them, and uploads, because only staff can add them. Nobody confirmed the dates that were read from them, and each date says so.

A new version from the same place on the intranet replaces the old one. An upload replaces an earlier upload for the same readers when it looks like a newer version of it, but never a circular of the college. If something is wrong, an administrator takes the notice back under **Manage notices**, corrects it and publishes it again.

Students then see it if it is meant for their role, department, batch and degree. They can read a short version in English or Tamil and set a reminder, which appears inside the website.

## Class updates

Teachers and class representatives write one line under **Class updates**, such as `jan 7 cse b lab eval 2 daa topics: backtracking, dp`. The page shows what it understood, and the class sees it as soon as it is posted. No language model is involved.

- A teacher can post to any class, with their name shown. A department administrator posts to their department, and a class representative only to their own class.
- Teachers and administrators choose the class representatives of their department on the same page.
- Students choose their section once. They see their own class only.
- Students can ask "which evaluations are there this week?" and then "make a study plan for it". The plan spreads the posted topics over the days that are left, names the unit of the syllabus for each and adds a past question on it, when papers of that course are stored. The day before is for revision and a whole paper.
- Students say "I finished k-map but not counters" or tick topics on the page, and the plan is made again from what is left. Asked on a later day, it moves what was missed to the days that remain. Only the student sees their own ticks.
- After a list of past questions, "answer the first one" writes a worked solution. Papers hold no answers, so a model writes it from what it knows, and it says so. The app calculates the sums in it again and a different model reviews the reasoning. Mistakes are sent back for correction, and whatever is still doubtful is named below the solution. Numbers inside tables are not checked. When the stronger models are used up, it says so instead of giving a weak solution.

### The Study page

**Study** brings this together for a student: the tests, assignments and official exams ahead, a plan for each day until then, and a place to study each topic.

- A topic opens its past questions. **Show answer** writes a worked solution, checked as described above and kept for 30 days for everyone who may see the question. The last day before a test opens a whole paper.
- **Ask and learn** is the assistant on the same page. "Explain this" is about the open topic, and "I finished counters" changes the plan.
- A student can add a test that nobody posted. Only they see it, not even administrators do.

### Learning a topic

- "Teach me normalization using pyqs", "explain deadlocks" or "quiz me on transactions" gets a lesson written by a model, always marked as such. The real past questions on the topic and the unit of the syllabus stand below it with their sources. When a past question was worked through, a second model reviews it if one is free. Without a matching question the lesson says so and calls its examples made up.
- "Important topics for dbms" counts what the stored papers ask most. "Unit wise pyqs" and "10 mark questions from unit 2" list questions. No model decides what is in these answers.
- When every model is at its limit, a worked solution or a lesson offers **Ask Gemini**. It copies the question, as a picture when its text has gaps, and opens Gemini, where the reader pastes it in their own account. The button also comes when an answer fails or takes longer than a minute. Questions about the university never get this button.
- Lessons and worked solutions are the only answers that don't come from a document. Facts about the campus never come from a model's own knowledge.
- A message that has nothing to do with studies or the campus, or that makes no sense, gets one fixed reply and no campus information.

Teachers can also add notices and question papers for their department on the Documents page.

## Question papers

Add a paper on the Documents page or drop it into `data/inbox/pyq/`. Each question is stored with its marks, unit and the place on the page where it is printed, so students see the original question with its figures. Scans are read as well and marked as such. Word files (.docx) work for papers too. A file that holds several papers is refused: add each of them as its own file. Check papers for handwritten names or roll numbers before adding them. A unit is shown only when the syllabus makes it clear.

`backend/scripts/fetch_papers.py` downloads papers from the university repository, one request a second. The repository can only be reached from the campus network:

```
cd backend
uv run python scripts/fetch_papers.py --list                       # the exams it holds, newest first
uv run python scripts/fetch_papers.py --match "CSE202|CSE212" --limit 100
uv run python scripts/ingest_cli.py --manifest ../data/import/papers/manifest.jsonl
```

An exam is one page with a file for each course, named after its course code, so match codes rather than names.

The reader adds up the marks it found and compares them with the maximum the paper prints. Both numbers are kept with the document (`marks_found`, `marks_printed`). When they differ, some marks were misread or the paper itself doesn't add up. The original is always shown beside the text.

Formulas and figures often get lost when text is taken out of a PDF. For such questions the page shows the printed picture instead of the text. Before an answer is written, a model that can see reads the question again from that picture. Its reading is shown with the answer, because it can be wrong too.

The archive has no answer keys, so answers are written by AI and say so.

## Keeping up with the intranet

Set `INTRANET_SYNC_HOURS=8` to have the worker read the public pages of the campus intranet three times a day. It works without the campus network. A platform administrator sees the last result on the Documents page and can start a check with **Check now**.

- New timetables, exam schedules, calendars and campus pages are added. New circulars go live at once, and one at the same address replaces the older one.
- A changed document replaces the one in use, which is hidden, not deleted. A new timetable or curriculum that holds less than half of the old one is refused until an administrator has looked at it.
- A few pages outside the usual sections were prepared by hand. When one changes, it is listed for a person and never replaced.
- A page has to be missing three times in a row before it is hidden. Curricula and circulars are never hidden by the check.
- A new curriculum is added only when its programme and year are clear and not taken yet. The others are listed for a person.

Set `PAPERS_PER_CHECK=25` to add up to that many new question papers each time. `PAPERS_MATCH` limits them, for example to `Database|Data Structures`. The archive opens only on the campus network and is skipped elsewhere.

Seating arrangements list students by roll number and are never stored. The site's `robots.txt` is followed, one page is asked for each second, and no login is used.

## How a question is read

- Ordinary questions are answered from the stored records, without a language model. A reader takes a message only when it understands every word of it. Otherwise the next reader is asked, and a language model comes last.
- Typing mistakes are put right ("when is the last shutlte"). Names of people and words that the documents print are never changed. When the reading is only a guess, the answer starts with "I read this as …".
- Short follow-ups such as "and on friday?", "from ab1?" or "what about 2pm" keep what was asked before.
- Greetings, thanks and "what can you do" get a fixed reply (`backend/app/services/small_talk.py`), so they cost none of the few free answers a day.
- A teacher whose full name in the user account is the one in the class timetables can ask "when is my next class" and "am I free on friday slot 4".
- Several questions in one message are answered one by one, and comparisons get one answer: "when are cse a and cse b both free", "which has more credits, os or coa". A part that has no answer is named, never dropped.
- How something is done (a lost ID card, a bonafide certificate, revaluation, hostel rules) is taken from the pages of the intranet. `backend/app/services/guides*.py` names the words that a page must print for each sentence. When the page no longer prints them, the sentence is left out.
- A message about suicide or self-harm first gets 112 and Tele-MANAS (14416), and then the help lines of the campus.

The words that students use are in `backend/app/campus/asked.txt`. Add a word there when it is taken for a typing mistake. Names of people don't belong in it.

## GPA calculator

The page **GPA calculator** and the chat ("os A, daa B+, coa 88, my cgpa is 7.8", "what sgpa do i need for 8.5 cgpa", then "what if os is A+") work out the expected SGPA, the new CGPA and what a wanted CGPA takes. Both use `backend/app/services/gpa_service.py`.

- Credits come from the stored curriculum, grade points and the formula from the regulations of the student's batch. Each has a link to its page.
- From letter grades the result is exact. From marks it is an estimate and says so: regular courses are graded relative to the class, and the regulations print marks for each grade only for online courses.
- Grades are not stored on the server by the page. They stay in the browser tab until it is closed. In the chat they are part of the conversation, like any other message.

## Timetables, teachers and holidays

These answers come from stored records and need no language model. A teacher's week is put together from the class timetables, so it shows classes only, not meetings. A document with the category `academic_calendar` is read day by day: holidays, working Saturdays that follow another weekday, and the start of semesters and exams.

## Food

A campus document with the category `mess_menu` is read day by day, for questions such as "what's for dinner today". Questions about the canteens are answered from the university's public ordering site: where a dish is sold, its price, and whether it is available now. The site is read only when somebody asks, at most once every five minutes, and is told nothing about the reader. Set `CANTEEN_SITE=` to turn this off.

## Places on campus

"Where is the library", "how do I walk from AB1 to AB3", "nearest ATM to AB2" and "where is C304" are answered without a language model. The places are kept in `backend/app/campus/places.json`, one line for each: its name, other names people use, what it stands next to, and where that is known from. To add a place, add a line and give either `xz` (metres east and south of 10.9027 N, 76.9006 E) or `at`, the building it is in. `paths.json` holds the walking paths. The stops and times of the campus shuttle are in `shuttle.json`; change them there when a new schedule comes out.

Questions that depend on where the reader is ("next shuttle", "nearest canteen", "how do I get to the library", "where am I") use the browser's location, if the reader allows it. The browser is asked only when such a question comes. The coordinates are used for that one answer and are not stored or logged; the saved answer can name the closest building or stop. A position outside the campus, or known only to more than 200 m, is not used, and the answer says so. Browsers give the location only to `https` sites and `localhost`.

Positions and paths come from [Amrita-3D-Map](https://github.com/IDEA-Amrita/Amrita-3D-Map) (map data © OpenStreetMap contributors, ODbL), checked against a photo of the campus signboard. Room numbers come from the intranet. Walking times are estimates.

### Events from mails

Mails about hackathons, workshops, talks and the like become events by themselves. They are listed under Events and answer questions such as "any hackathons this week?".

1. Create a Gmail account that is used for nothing else. Turn on 2-step verification and create an app password at <https://myaccount.google.com/apppasswords>.
2. Put the address into `EVENTS_MAIL_USER` and the app password into `EVENTS_MAIL_PASSWORD` in `.env`, then run `docker compose up -d backend worker`.
3. In Outlook, make a rule that **redirects** the mails of the senders you want to that address. "Forward" replaces the sender, so such mails can't be recognised. Two or three people can have the same rule: a mail is taken once.
4. The first mail of each sender waits under Documents, for the platform administrator. "Always publish this sender" lets all later ones through. `@amrita.edu` can stand for everybody there.

What to know:

- The mailbox is opened read-only. Nothing in it is changed or deleted.
- The sender must be proven by the signature of the mail, as checked by the mail server. A mail that only claims to come from a trusted sender waits for the administrator.
- Greetings, signatures, phone numbers and private addresses are removed. Then the text goes to the language models in `.env`. Mails about single people, such as marks, fees or selection lists, are dropped without keeping their text.
- A date, place or name is kept only when the mail prints it. A mail without a date shows its own words. Every event shows the mail it came from.
- Another server than Gmail needs `EVENTS_MAIL_HOST`, and `EVENTS_MAIL_CHECKED_BY` with the name it writes at the start of its `Authentication-Results`.

## Work on it

You also need [uv](https://docs.astral.sh/uv/) and Node.js 24. The commands are the same on Windows, macOS and Linux.

```
docker compose up -d --wait postgres redis

cd backend
uv sync
uv run alembic upgrade head
uv run python scripts/seed.py
uv run uvicorn app.main:app --reload
uv run arq app.workers.arq_settings.WorkerSettings    # in a second terminal

cd frontend
npm install
npm run dev
```

Stop the `backend`, `worker` and `frontend` containers first if they are running, because they use the same ports.

## Check a change

```
cd backend
uv run ruff check .
uv run mypy app scripts
uv run pytest

cd frontend
npm run lint
npm run typecheck
```

With documents loaded, `uv run python ../evaluation/runner.py` asks the running system questions with known answers, and `../evaluation/report.py` scores the latest runs against the project's targets. The results are in [docs/EVALUATION.md](docs/EVALUATION.md).

The tests create their own database, `campusos_test`, and never touch your development data.

## How it is built

| Part | Choice |
|---|---|
| Website | Next.js, TypeScript, Tailwind CSS |
| API | FastAPI, SQLAlchemy (async) |
| Database | PostgreSQL 16 with pgvector, 768-dimension vectors and HNSW indexes |
| Background work | Redis and ARQ |
| Search vectors | `BAAI/bge-base-en-v1.5` in 8-bit form, run locally, so there is no usage limit |
| Exact facts | Timetable, exam and course questions are answered from stored records, without waiting for a language model to write |
| Other answers | Groq, Cloudflare and Gemini free tiers, which stand in for each other, or a local Ollama model |

Three rules hold everywhere:

- Access is checked before anything is searched. `backend/app/services/rbac.py` decides which documents a user may read.
- An answer comes only from the documents found, with a checked source, or the assistant says it does not know.
- Dates read from a notice are unofficial until an administrator confirms them.
