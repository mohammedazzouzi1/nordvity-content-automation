# Nordvity Content Automation

## Purpose

Nordvity Content Automation is a platform for automating social media content
workflows — from sourcing and processing content to publishing across
platforms, with AI assistance along the way.

## Current Status

**MVP under active development.** Completed so far: project bootstrap
(Milestone 1), local Docker infrastructure (Milestone 2), a database
foundation (Milestone 3), and a social sources & content ingestion
foundation (Milestone 4) — source management, a provider abstraction for
Instagram/TikTok/Facebook, URL validation/normalization, and a discovery
service that persists deduplicated `Video` rows. **No real scraping,
downloading, video processing, or publishing has been implemented yet** —
see "Social Sources & Content Ingestion" below for exactly what that means.
No authentication, AI, or analytics either.

## Architecture Overview

A decoupled backend/frontend monorepo:

- **backend** — FastAPI REST API, backed by PostgreSQL (via async SQLAlchemy
  + Alembic) and Redis, with a worker process for background jobs.
- **frontend** — Next.js dashboard that consumes the backend API.
- **infrastructure** — deployment and infrastructure-as-code assets
  (placeholder for now).

Local development is orchestrated with Docker Compose.

## Tech Stack

| Layer      | Technology                          |
|------------|--------------------------------------|
| Backend    | Python 3.12+, FastAPI, Pydantic, Uvicorn |
| Database   | PostgreSQL, SQLAlchemy 2.x (async, asyncpg), Alembic |
| Frontend   | Next.js, TypeScript, Tailwind CSS    |
| Cache/Queue| Redis                                |
| Testing    | pytest (backend, against real PostgreSQL) |
| Infra      | Docker, Docker Compose               |

## Repository Structure

```
/
├── backend/            # FastAPI application
│   ├── app/
│   │   ├── api/             # route definitions (health, partners)
│   │   ├── core/             # config, settings
│   │   ├── db/                 # SQLAlchemy declarative base, async engine/session, get_db
│   │   ├── models/              # SQLAlchemy models + enums
│   │   ├── schemas/              # Pydantic schemas
│   │   ├── repositories/          # data-access functions per model
│   │   ├── services/               # business logic (validation, orchestration)
│   │   ├── providers/               # social platform provider abstraction
│   │   │   └── social/               # base contract + instagram/tiktok/facebook + registry
│   │   ├── workers/                  # background jobs / Celery tasks
│   │   ├── storage/                   # storage access layer
│   │   └── main.py                    # app entry point
│   ├── alembic/          # migration environment + versions/
│   ├── alembic.ini
│   ├── tests/
│   └── requirements.txt
├── frontend/            # Next.js + TypeScript + Tailwind app
├── infrastructure/       # deployment / IaC (placeholder)
├── docs/                 # documentation
├── scripts/               # dev/ops scripts
├── storage/                # local media storage (gitignored contents)
├── .env.example
├── docker-compose.yml
└── CLAUDE.md
```

## Local Development Prerequisites

- Python 3.12+
- Node.js 20+ and npm
- Docker + Docker Compose (for full-stack local runs)

## How to Start the Project

### Option A — Docker Compose (full stack)

The full stack — PostgreSQL, Redis, the FastAPI backend, a Celery worker, and
the Next.js frontend — runs entirely in Docker. You do not need PostgreSQL or
Redis installed on the host.

**1. Prerequisites**

- Docker Desktop (Docker Engine + Docker Compose v2)

**2. Environment setup**

Copy the example environment file and adjust values if needed:

```bash
cp .env.example .env
```

**3. Start the stack**

```bash
docker compose up --build
```

Add `-d` to run in the background:

```bash
docker compose up --build -d
```

- Backend: http://localhost:8000/health
- Frontend: http://localhost:3000

**4. Check service status**

```bash
docker compose ps
```

All services (`postgres`, `redis`, `backend`, `worker`, `frontend`) should be
`Up` (postgres/redis show `healthy` once their healthchecks pass).

**5. View logs**

```bash
docker compose logs -f
```

Or for a single service:

```bash
docker compose logs -f backend
```

**6. Rebuild after dependency changes**

```bash
docker compose up --build
```

**7. Stop the stack**

```bash
docker compose down
```

This stops and removes the containers but keeps the named volumes
(`postgres_data`, `redis_data`), so database data persists across restarts.
Only add `-v` if you intentionally want to wipe that data.

**8. Run backend tests**

```bash
docker compose exec backend pytest
```

### Option B — Run services individually

Backend:

```bash
cd backend
python -m venv .venv
./.venv/Scripts/activate       # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## How to Run Tests

Backend (runs against real PostgreSQL, never SQLite — a dedicated
`<db>_test` database is created and migrated automatically by
`backend/tests/conftest.py`):

```bash
cd backend
pytest
# or, inside Docker:
docker compose up -d postgres
docker compose exec backend pytest
```

Frontend (build check):

```bash
cd frontend
npm run build
npm run lint
```

## Database

The database layer uses async SQLAlchemy 2.x (`AsyncEngine`/`AsyncSession`
via asyncpg) with Alembic migrations as the single source of truth for
schema — `Base.metadata.create_all()` is never used to manage schema.

Core models (`backend/app/models/`) support the conceptual workflow
`Partner → Source → Video → (ProcessingJob | Publication)` without
implementing any of the actual scraping/download/processing/publishing
logic, which is scoped to future milestones.

**Run migrations** (from `backend/`; set `DATABASE_URL` to point at
`localhost` when running on the host, or rely on `.env` when running inside
Docker):

```bash
docker compose up -d postgres

cd backend
alembic upgrade head             # apply all migrations
alembic downgrade -1              # roll back one revision
alembic revision --autogenerate -m "message"   # generate a new migration
```

**Health checks:**

- `GET /health` — process liveness, no dependencies.
- `GET /health/db` — executes `SELECT 1` against PostgreSQL; only returns
  `200` if the database is reachable.

**Verification endpoints** — minimal, not a full CRUD API:

- `POST /api/v1/partners` / `GET /api/v1/partners` / `GET /api/v1/partners/{id}`
- `POST /api/v1/partners/{id}/sources` — create a Source under a Partner
- `GET /api/v1/partners/{id}/sources` — list a Partner's Sources
- `GET /api/v1/sources/{id}` / `PATCH /api/v1/sources/{id}` — retrieve /
  update (profile URL, external id, `is_active`) a Source
- `POST /api/v1/sources/{id}/ingest` — trigger discovery for a Source (see
  below)

## Social Sources & Content Ingestion

**Conceptual workflow:** `Partner → Source → discover videos → download →
filter/process → publish`. Milestone 4 builds the foundation for the
"discover videos" step only.

**Provider abstraction** (`backend/app/providers/social/`) — a
`SocialProvider` contract (`validate_source`, `fetch_source_metadata`,
`discover_videos`, `fetch_video_metadata`) implemented once per platform
(Instagram, TikTok, Facebook), selected via `providers/social/registry.py`.
This is the only seam that's allowed to know how a platform's URLs/content
are shaped — API routes never talk to providers or the database directly
(`API → service → provider → repository`).

**What's real vs. not, per provider:**

| Capability | Status |
|---|---|
| Source URL validation/normalization | ✅ Implemented and tested for all 3 platforms |
| `discover_videos` / `fetch_source_metadata` / `fetch_video_metadata` | ❌ Raise `ProviderNotImplementedError` — no real platform integration exists yet |

Calling `POST /api/v1/sources/{id}/ingest` against any real source today
returns **`501 Not Implemented`** with a clear message — never fake data.

**URL normalization** (`backend/app/services/url_normalization.py`) — pure,
framework-independent validation for Instagram/TikTok/Facebook profile
URLs: strips `www.`, trailing slashes, and tracking/query parameters;
rejects unsupported URL forms (e.g. individual post URLs, non-profile
pages) with a specific error rather than guessing.

**Ingestion service** (`backend/app/services/ingestion_service.py`)
orchestrates: load Source → resolve provider → require `is_active` →
`discover_videos` → deduplicate against existing `Video` rows
(`source_id + external_id`, enforced at the database level too) → persist
new videos → return a summary (`discovered`/`created`/`duplicates`/`failed`
counts). This orchestration is fully tested using an in-test fake provider
(never shipped in application code) so dedup/error-handling logic doesn't
depend on a real platform integration existing.

**Background jobs:** `app/workers/ingestion_tasks.py` adds a minimal Celery
task (`app.workers.ingest_source`) wrapping the ingestion service, since
Redis/Celery infrastructure already exists from Milestone 2. It is **not**
wired into the API yet — `POST /sources/{id}/ingest` still runs
synchronously. The task is the extension point for a future
scheduler/async execution milestone.

## Git Workflow

```
main → develop → feature/*
```

- `main` is protected and never committed to directly.
- All work happens on `feature/*` branches created from `develop`.
- Feature branches must have a clean, fully committed working tree before
  review/merge.
- No force pushes, no direct merges to `main`.

## Environment Configuration

Copy `.env.example` to `.env` and fill in local values. Never commit a `.env`
file with real secrets — see `CLAUDE.md` for the full security policy.
