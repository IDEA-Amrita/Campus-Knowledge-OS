# Run it on a server

The whole system runs on one Linux server with Docker. `docker-compose.prod.yml` adds the production settings: HTTPS, no open database or API ports, no development accounts, limited log files and a daily backup.

You need:

- A server with at least 2 processors, 4 GB of memory and 20 GB of disk.
- A name, such as `campus.example.edu`, that points to it. Ports 80 and 443 must be reachable.

## Install

1. Get the code and copy `.env.example` to `.env`. Set these values:

   | Setting | Value |
   |---|---|
   | `SITE_ADDRESS` | The name of the website, without `https://` |
   | `POSTGRES_PASSWORD` | A new password of letters and digits. The development one is refused |
   | `JWT_SECRET_KEY` | A new secret. The file shows how to create one |
   | `GEMINI_API_KEY`, `GROQ_API_KEY`, `MISTRAL_API_KEY`, or `CLOUDFLARE_ACCOUNT_ID` with `CLOUDFLARE_API_TOKEN` | At least one |

   Then make the file private: `chmod 600 .env`.

2. Let the application write to its folders. It runs as user 10001, not as root:

   ```
   mkdir -p data/storage data/inbox/{campus,curriculum,notices,pyq} data/backups
   sudo chown -R 10001 data/storage data/inbox
   ```

3. Start it:

   ```
   export COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml
   docker compose up -d --build --wait
   ```

   Set `COMPOSE_FILE` again in every new session, or add it to `.env`. Without it, the development settings are used.

4. Create the first administrator. The command prints a password once:

   ```
   docker compose exec backend python scripts/accounts.py add --email name@example.edu --name "Full Name" --role platform_admin
   ```

5. Sign in, change the password under your name, and add documents.

The certificate is requested on the first visit and renewed automatically.

## Accounts

`scripts/seed.py` refuses to run in production, because its password is public. To create many accounts, prepare a CSV with the columns `email`, `full_name` and `role`, and optionally `department_code`, `regulation_year` and `batch_year`:

```
docker compose cp people.csv backend:/tmp/people.csv
docker compose exec backend python scripts/accounts.py import /tmp/people.csv --passwords /tmp/passwords.csv
docker compose cp backend:/tmp/passwords.csv .
docker compose exec backend rm /tmp/passwords.csv
```

Send each person their password and delete the file. `accounts.py reset`, `disable` and `enable` take an email address. Each signs the person out everywhere.

## Backups

The database is saved to `data/backups` once a day and kept for 14 days. The uploaded files are in `data/storage`. Copy both to another machine, since a backup on the same disk doesn't survive a broken disk.

To check a backup, restore it into a separate database first:

```
docker compose exec postgres createdb -U campusos restore_check
docker compose exec -T postgres pg_restore -U campusos -d restore_check --no-owner < data/backups/FILE.dump
```

To replace the live database with a backup, stop the application first. This discards everything added since the backup:

```
docker compose stop backend worker
docker compose exec -T postgres pg_restore -U campusos -d campusos_db --clean --if-exists --no-owner < data/backups/FILE.dump
docker compose up -d --wait
```

## Update

```
docker compose exec backup sh -c 'pg_dump -Fc -f /backups/before-update.dump'
git pull
docker compose up -d --build --wait
```

Database changes are applied before the new version starts.

## Check that it works

- `https://SITE/api/v1/health` shows the state of the database, the queue and the worker. `degraded` means that the worker isn't running, so new documents wait.
- `docker compose logs -f backend worker` shows one line per request. Passwords, tokens and questions are not logged.
- The **Audit log** page shows who signed in, added or changed something.

## When the campus sites can't be reached from Docker

The intranet and the question paper archive use addresses that start with `172.17`, which Docker also takes for its own network. Containers then can't reach them, although the computer can. Add `"bip": "192.168.200.1/24"` to Docker's `daemon.json` (any private range that your network doesn't use) and restart Docker.

## Limits to know about

- The free Groq plan allowed 100 requests a day for each model, and the free Gemini plan 20, when checked in December 2026. Cloudflare's free allowance covers roughly 75 answers a day. Timetable, exam, course, holiday and food answers don't use them. For a whole campus, plan for a paid key or a local model.
- Everything runs on one server. There is no automatic failover.
- There is no sign-in with the university account and no email for forgotten passwords. An administrator resets them.
