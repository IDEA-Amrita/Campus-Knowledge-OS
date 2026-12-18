# Shared development deployment

This setup runs the FastAPI API and RQ ingestion worker on Railway, uses Supabase for PostgreSQL with pgvector and private document storage, and uses Upstash Redis for the queue. Each teammate can use the same frontend URL and API. Keep provider credentials and database credentials in service variables; never put them in frontend variables or commit them.

## What this repository supports

- Railway builds the root `Dockerfile`. Create separate API and worker services from the same project directory. Set `SERVICE_ROLE=api` on the API and `SERVICE_ROLE=worker` on the worker.
- The API reads `PORT` from Railway. The worker listens on `campus-os-ingestion`.
- Local development continues to use local file storage. Hosted services must both set `DOCUMENT_STORAGE_BACKEND=supabase`, because Railway service filesystems are not shared.
- This branch's AI integration currently uses the OpenAI-compatible settings and requires 1536 dimensional embeddings. Set the provider variables only after choosing/configuring the provider that is present in the deployed code. The Gemini integration discussed by the team lead must be merged into the deployed code before setting Gemini-specific variables; this guide does not add or assume that integration.

## 1. Create the Supabase project

1. Create a Supabase project and save its database password in a password manager.
2. In the Supabase SQL editor, enable the extensions needed by the current migrations:

   ```sql
   create extension if not exists vector;
   create extension if not exists pg_trgm;
   ```

3. In Storage, create a **private** bucket named `campus-documents`. Set its file size limit to at least 50 MiB. Restrict allowed MIME types to `application/pdf`, `text/plain`, and `text/markdown` if the dashboard offers that setting.
4. Copy the project URL and the service-role/secret key for server use. This key bypasses Storage access policies, so keep it only in Railway API and worker variables. Never use it in the browser.
5. Copy a PostgreSQL **direct** connection string, or a **session pooler** connection string on port 5432 if the Railway network cannot reach the direct host. Do not use Supavisor transaction pooler (port 6543): this app relies on session-level PostgreSQL advisory locks. Convert the URI scheme from `postgresql://` to `postgresql+asyncpg://` for the application. URL-encode special characters in the username/password if required.

Apply migrations with a database role that is allowed to create/alter the schema and extensions. For regular app runtime, use a least-privilege application role if the project schema grants allow it. Do not run migrations concurrently from both services.

## 2. Create the Upstash Redis database

1. Create an Upstash Redis database in a region near Railway.
2. Copy its native Redis connection URL, including TLS (`rediss://`). Use this as `REDIS_URL` on both Railway services.
3. Do not use `UPSTASH_REDIS_REST_URL` or the REST token. RQ needs the native Redis protocol and a blocking list pop to wait for jobs.

## 3. Deploy the backend to Railway

1. Install the Railway CLI and sign in, or connect the project repository in Railway. CLI deployment from the project folder does not require installing the Railway GitHub App.
2. Create a Railway project and deploy this repository's root directory so Railway detects the root `Dockerfile`.
3. Create two services from the same source/build:
   - **api**: set `SERVICE_ROLE=api`, generate a public domain, and use `/health` as the health-check path.
   - **worker**: set `SERVICE_ROLE=worker`; do not generate a public domain.
4. Set the following variables on **both** services (Railway supports copying/shared variables between services):

   ```text
   POSTGRES_URL=postgresql+asyncpg://<db-user>:<db-password>@<db-host>:5432/postgres
   MIGRATION_DATABASE_URL=postgresql+asyncpg://<migration-user>:<migration-password>@<db-host>:5432/postgres
   REDIS_URL=rediss://<upstash-user>:<upstash-password>@<upstash-host>:<tls-port>
   DOCUMENT_STORAGE_BACKEND=supabase
   SUPABASE_URL=https://<project-ref>.supabase.co
   SUPABASE_SERVICE_ROLE_KEY=<server-only-secret>
   SUPABASE_STORAGE_BUCKET=campus-documents
   JWT_SECRET_KEY=<unique-random-secret-at-least-32-characters>
   MAX_UPLOAD_BYTES=52428800
   ```

   Put actual credentials into Railway's variable editor, not into this file. Use the same database for runtime and migrations only if its assigned role has the required permissions. `POSTGRES_URL` is the runtime connection; `MIGRATION_DATABASE_URL` is for Alembic.
5. Configure a one-time migration command against Railway's service environment before opening the app: from the Railway service shell/deploy command run `python -m alembic upgrade head` in `/app/backend`. Confirm it completes, then deploy/start the API and worker. If using Railway's pre-deploy command field, enter `python -m alembic upgrade head` and ensure the service working directory is `/app/backend` (the image already sets this). Do not let both API and worker independently run migrations.
6. Set `ALLOWED_ORIGINS` on the API to the exact frontend origin, for example `https://campus-knowledge-os.up.railway.app` (no trailing slash). The worker does not need CORS configuration.
7. Add the chosen AI provider's server-side settings once the matching provider code is in this deployment. The current schema and code require embedding dimension 1536; keep document and query embedding models/dimensions consistent.
8. Confirm the API's `/health` endpoint returns healthy and Railway shows the worker listening on `campus-os-ingestion`.

## 4. Publish the frontend

The frontend must also be hosted so teammates do not depend on a laptop. Create a Railway service rooted at `frontend` (or deploy the frontend to another static host), use its supported Node build, and set:

```text
VITE_API_URL=https://<api-domain>/api/v1
```

Build and publish the frontend, then copy its public origin into the API's `ALLOWED_ORIGINS`. Since Vite embeds `VITE_*` values at build time, redeploy the frontend after changing that variable. Do not put database, Redis, JWT signing, AI, or Supabase service-role credentials in any `VITE_*` variable.

## 5. Share access with teammates

Send teammates the frontend URL and the intended test accounts through your team's approved password-sharing method. Keep Railway, Supabase, and Upstash dashboards restricted to maintainers. Teammates using the hosted UI do not need local Docker, PostgreSQL, Redis, or API processes. Agree on who may upload/delete shared documents and avoid putting real student or confidential records in a development environment.

## Local workflow remains available

For local development, keep `DOCUMENT_STORAGE_BACKEND=local`, `STORAGE_DIR=./data/documents`, and local `POSTGRES_URL`/`REDIS_URL` values in your ignored `.env`. Do not copy hosted service credentials into `.env.example` or commit `.env`.
