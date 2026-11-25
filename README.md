# Vet Clinic Workflow Automation

A single-clinic app for vet clinic workflow automation (scheduling, records, billing).

## Stack

- Backend: Python 3.13 + FastAPI, SQLAlchemy 2.0 + Alembic, PostgreSQL
- Frontend: React + TypeScript (Vite)
- Local infra: Docker Compose (Postgres)

## Prerequisites

- Python 3.13+
- Node 20+ / npm
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (for Postgres)

## Setup (PowerShell)

### 1. Start Postgres

```powershell
Copy-Item .env.example .env
docker compose up -d
docker compose ps    # postgres should show "healthy"
```

### 2. Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe -m alembic upgrade head
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Verify: open http://localhost:8000/api/health — should return `{"status":"ok","environment":"development"}`.

Run tests: `.venv\Scripts\python.exe -m pytest`

> Note: `backend/.env`'s `DATABASE_URL` credentials must match the root `.env` used by `docker-compose.yml` — they're two separate files by design (backend config vs. compose config), kept in sync manually.

### 3. Frontend

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Verify: open http://localhost:5173 — should show a "Backend health check" page with a live `status: ok` response fetched from the FastAPI backend. If you see a CORS or fetch error instead, make sure `backend/.env`'s `BACKEND_CORS_ORIGINS` includes `http://localhost:5173` and restart uvicorn.

## Windows notes

- If venv activation is blocked by execution policy, either run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first, or just call `.venv\Scripts\python.exe` / `.venv\Scripts\pip.exe` directly without activating.
- PowerShell 5.1 has no `&&` — the commands above are already written to run one line at a time.
- This repo may sit under a OneDrive-synced `Documents` folder. If `uvicorn --reload` or Vite HMR misbehave with file-lock errors, exclude this folder from sync or move the working copy to a non-synced path.
- If port 5432 is already in use by a local Postgres install, override `POSTGRES_PORT` in the root `.env` instead of editing `docker-compose.yml`.

## Project layout

```
backend/
  app/
    api/        # FastAPI routers
    core/       # cross-cutting conventions (auth deps, security)
    db/         # SQLAlchemy base/session
    models/     # ORM models (users, owners, pets, appointments, invoices)
    config.py   # pydantic-settings
    main.py     # FastAPI app entrypoint
  alembic/      # migrations
  tests/
frontend/
  src/
    api/        # backend API client functions
    pages/      # page components
    config.ts   # env-driven config
docker-compose.yml   # Postgres for local dev
docker-compose.prod.yml  # production overlay: HTTPS (Caddy), nightly backups
ops/                 # Caddyfile, backup.sh, restore-test.sh
```

## Roles

There are two kinds of people:

- **Vet** - everyone who works at the clinic (the vet and their assistants). One role, full access, on every device. Sign each device in with a clinic login.
- **Owner** - the pet owner. No login. They only self-check-in and look at their queue number.

Because everyone staff-side has full access, who did what is recorded by name instead: on each device pick who is working from **Working as** at the top (one tap per shift, no PIN). The manager-only distinction is gone; **Staff** (names for that picker) and **Audit** (who changed visit notes, prescriptions, invoices, prices and statuses, with old and new values) are open to any signed-in device. Assistants can fill in the **Pre-check** (temperature, weight, what the owner reports) on each appointment, kept separate from the vet's visit notes.

Create a device login from `backend/`: `python -m scripts.create_login frontdesk@clinic.com "Front desk"`. Sign-in is rate limited per IP and per account, tokens last 8 hours, and changing the password signs out other sessions.

Heads-up: "Working as" is accountability, not security. Anyone at a device can pick any name.

## Settings worth setting

- `CLINIC_TIMEZONE` (IANA name, e.g. `Asia/Kuala_Lumpur`; default `UTC`): decides when "today" starts and when queue ticket numbers reset. Timestamps are still stored as UTC.
- `ACCESS_TOKEN_EXPIRE_MINUTES` (default 480): login lifetime.

## Triage safety

`backend/app/ai/red_flags.py` forces Tier 1 (without calling the model) for seizure, collapse, breathing trouble, poisoning, major trauma, uncontrolled bleeding and bloat. It deliberately over-triages. Triage output is labelled decision support for staff to confirm.

Measure it: `python -m scripts.eval_triage` (rules only) or `--llm` (full pipeline, needs DB + `GROQ_API_KEY`). It reports under-triage against `backend/tests/triage_eval/cases.jsonl`. Those labels were not written by a vet; have one review them.

## Production

```powershell
# root .env: CLINIC_DOMAIN, a real POSTGRES_PASSWORD; backend/.env: JWT_SECRET_KEY,
# BACKEND_CORS_ORIGINS=["https://<CLINIC_DOMAIN>"], CLINIC_TIMEZONE, and the real API keys
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Caddy serves HTTPS (automatic certificates) on 80/443; nothing else is published. A backup service writes a dump to `./backups` nightly and keeps 30 days. **Copy `./backups` off the machine**, and test restores:

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --entrypoint sh backup /ops/restore-test.sh
```

Secrets: `.env` files are git-ignored. Never share the project folder with `.env` or `.git` inside; rotate any key that has been shared.
