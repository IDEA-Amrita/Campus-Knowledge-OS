# Development Guide

> **Document Status:** Planned workflow — the codebase does not yet exist. This guide describes the intended setup and conventions for the project. Update this document as infrastructure is created.

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Repository Structure](#repository-structure)
- [Environment Setup](#environment-setup)
- [Running the Backend](#running-the-backend)
- [Running the Frontend](#running-the-frontend)
- [Running Background Workers](#running-background-workers)
- [Database Migrations](#database-migrations)
- [Running Tests](#running-tests)
- [Code Conventions](#code-conventions)
- [Debugging and Logging](#debugging-and-logging)

---

## Prerequisites

| Tool | Version | Installation |
|---|---|---|
| Python | 3.11+ | [python.org](https://python.org) |
| Node.js | 20 LTS | [nodejs.org](https://nodejs.org) |
| Docker | 24+ | [docker.com](https://docker.com) |
| Docker Compose | 2.x | Bundled with Docker Desktop |
| Tesseract OCR | 5.x | `brew install tesseract` / `apt install tesseract-ocr` / [Windows installer](https://github.com/tesseract-ocr/tesseract) |
| Git | 2.x | Pre-installed on most systems |

---

## Repository Structure

See the [Repository Structure section of README.md](../README.md#10-repository-structure) for the full intended layout. At the time of writing, only `README.md` and the `docs/` directory exist.

---

## Environment Setup

### 1. Clone the repository

```bash
git clone https://github.com/IDEA-Amrita/Campus-Knowledge-OS.git
cd Campus-Knowledge-OS
```

### 2. Create `.env` from template [planned — file does not yet exist]

```bash
cp .env.example .env
```

Edit `.env` with your credentials. Required variables:

```bash
# Database
POSTGRES_URL=postgresql+asyncpg://campusos:password@localhost:5432/campusos_db

# Redis
REDIS_URL=redis://localhost:6379/0

# LLM
LLM_PROVIDER=openai          # openai | gemini | ollama
LLM_API_KEY=sk-...

# Embedding
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSIONS=1536    # Must match pgvector column dimension

# Auth
JWT_SECRET_KEY=...
JWT_ALGORITHM=HS256
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60

# Frontend
NEXT_PUBLIC_API_URL=http://localhost:8000
ALLOWED_ORIGINS=http://localhost:3000
```

### 3. Start infrastructure services [planned]

```bash
docker compose up -d postgres redis
```

This starts:
- PostgreSQL 16 with pgvector on port 5432.
- Redis 7 on port 6379.

---

## Running the Backend [planned]

```bash
cd backend
python -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate
pip install -r requirements.txt

# Apply database migrations
alembic upgrade head

# Start the development server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The API will be available at `http://localhost:8000`. Auto-generated OpenAPI docs are at `http://localhost:8000/docs`.

---

## Running the Frontend [planned]

```bash
cd frontend
npm install
npm run dev
```

The web application will be available at `http://localhost:3000`.

---

## Running Background Workers [planned]

```bash
cd backend
source venv/bin/activate
rq worker --with-scheduler campus-os-ingestion
```

Workers process document ingestion jobs from the Redis queue.

---

## Database Migrations

All schema changes are managed via Alembic.

```bash
# Apply all pending migrations
alembic upgrade head

# Create a new migration (after modifying SQLAlchemy models)
alembic revision --autogenerate -m "describe the change"

# Roll back one migration
alembic downgrade -1

# View migration history
alembic history
```

> **Important:** The `vector(N)` dimension in embedding columns is fixed at the first migration. Coordinate with the team before applying migrations if the embedding model (and therefore dimension) has not yet been confirmed.

---

## Running Tests [planned]

```bash
# Backend unit and integration tests
cd backend
pytest tests/ -v --tb=short

# Backend tests with coverage
pytest tests/ --cov=app --cov-report=html

# Frontend tests
cd frontend
npm test

# Run only the RAG evaluation benchmark
cd backend
python -m pytest tests/evaluation/ -v -k "benchmark"
```

---

## Code Conventions

### Python

| Convention | Tool | Config |
|---|---|---|
| Formatting | Black | `pyproject.toml` |
| Import sorting | isort | `pyproject.toml` |
| Linting | Ruff | `pyproject.toml` |
| Type checking | mypy | `mypy.ini` |

Run all checks before committing:
```bash
black app/ tests/
isort app/ tests/
ruff check app/ tests/
mypy app/
```

### TypeScript

| Convention | Tool | Config |
|---|---|---|
| Formatting | Prettier | `.prettierrc` |
| Linting | ESLint | `.eslintrc.json` |

```bash
npm run lint
npm run format
```

### Commit Messages

Follow Conventional Commits:

```
feat(curriculum): add prerequisite chain extraction
fix(notices): correct SHA-256 dedup comparison logic
docs(api): document curriculum query endpoint
refactor(retrieval): extract reranker into separate class
test(curriculum): add benchmark for PE/NPE separation
```

---

## Debugging and Logging

The backend uses Python's `structlog` library for structured JSON logging (planned). Log levels:

- `DEBUG`: Detailed per-step pipeline activity (ingestion stages, retrieval steps).
- `INFO`: Request lifecycle events, job state transitions.
- `WARNING`: Anomalies in document structure, low-confidence extractions.
- `ERROR`: Failed ingestion jobs, unhandled exceptions.

Every log record includes `request_id` (for HTTP requests) or `job_id` (for background jobs) for correlation.

In development, structured logs are pretty-printed to the console. In production (planned), they are written as NDJSON.
