# Campus Knowledge OS

An assistant for Amrita Vishwa Vidyapeetham, Coimbatore. It answers questions about courses, notices, question papers, timetables and campus life from approved university documents, and shows the page each answer came from.

Developed under IDEA (Innovative Design, Engineering and Applications).

## Status

| Milestone | What it adds | Status |
|---|---|---|
| M0 | Accounts, access rules, database, app layout | Done |
| M1 | Document upload, curriculum and campus answers, chat with memory | Next |
| M2 | Curriculum accuracy and a 50-question evaluation | |
| M3 | Notices with administrator review | |
| M4 | Question papers | |
| M5 | Full testing and release | |

## Run it

You need Docker.

1. Copy `.env.example` to `.env` and set `JWT_SECRET_KEY`. A free [Google AI Studio](https://aistudio.google.com) key goes in `GEMINI_API_KEY`.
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

The tests create their own database, `campusos_test`, and never touch your development data.

## How it is built

| Part | Choice |
|---|---|
| Website | Next.js, TypeScript, Tailwind CSS |
| API | FastAPI, SQLAlchemy (async) |
| Database | PostgreSQL 16 with pgvector, 768-dimension vectors and HNSW indexes |
| Background work | Redis and ARQ |
| Search vectors | `BAAI/bge-base-en-v1.5`, run locally, so there is no usage limit |
| Written answers | Gemini free tier, with Groq or a local Ollama model as alternatives |

Three rules hold everywhere:

- Access is checked before anything is searched. `backend/app/services/rbac.py` decides which documents a user may read.
- An answer comes only from the documents found, with a checked source, or the assistant says it does not know.
- Dates read from a notice are unofficial until an administrator confirms them.
