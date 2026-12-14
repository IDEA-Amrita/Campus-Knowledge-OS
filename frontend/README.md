# Campus Knowledge OS frontend

A separate React + TypeScript frontend for the FastAPI implementation in `../backend`. The UI follows the implemented API contract and uses backend JWT sessions for protected access.

## Start locally

1. Start PostgreSQL and Redis, then start the backend from `../backend` on `http://127.0.0.1:8001` (see `../backend/README.md`).
2. From this folder, copy `.env.example` to `.env` if you need a custom backend address, then run `npm ci`.
3. Run `npm run dev` and open Vite's URL (normally `http://localhost:5173`). Vite proxies `/api/*` and `/health` to `VITE_BACKEND_URL` (defaults to `http://127.0.0.1:8001`), so local development does not need a CORS change.
4. Sign in with a student or admin account created by the backend seed process. The frontend does not create accounts.

The backend must be configured and running for sign-in, scoped searches and document operations. Run `npm run build` to generate `dist/` for deployment.

## Backend connection

`VITE_API_URL` sets the API prefix. The default is `/api/v1`, served locally through the Vite proxy. For a separately hosted API, set it to that API's full URL, for example `https://api.example.edu/api/v1`, and configure backend `ALLOWED_ORIGINS` to include the deployed frontend origin. The health check uses the same host at `/health`.

Never put backend secrets or provider keys in frontend environment variables. Session storage holds the short-lived access token and clears it when the browser tab session ends.

## Implemented modules

- Overview with live backend status, current notices, course count and upcoming events.
- Campus source search with source excerpts; curriculum query with grounded response and abstention handling.
- Course catalogue and details, announcements, PYQ search, campus information, timetable and calendar.
- Role-gated document upload and ingestion status for department and platform administrators.
- Login, `/auth/me`, access-token refresh and logout.

Proposal features such as payment systems, scholarship rules, deterministic placement checks, saved study collections, profile editing and complete resource catalogs are not exposed by the current backend API. The frontend does not imply those services are available.

Admin API workbench in the Manage section exposes the backend's remaining implemented curriculum, notice, PYQ, schedule, campus information, document ingestion and user administration calls. Platform audit log is only available to platform administrators. The workbench sends real authenticated requests and displays backend responses; it does not bypass backend role or department checks.

For a custom local backend address, set `VITE_BACKEND_URL` in a local `.env` file. Vite uses it as the proxy target, and the API status view reports that address when the service cannot be reached. `frontend/.env.example` lists both supported variables. A separately hosted backend can instead be selected with the full `VITE_API_URL` described above.
