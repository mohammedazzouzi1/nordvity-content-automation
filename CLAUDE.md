# CLAUDE.md

Guidance for Claude Code (and other AI assistants) working in this repository.

## Project Purpose

Nordvity Content Automation is a platform for automating social media content
workflows (future scope: downloading, processing, and publishing content
across social platforms, with AI assistance). The project is an MVP under
active development — most business functionality does not exist yet.

## Architecture

Monorepo with a decoupled backend/frontend:

- **backend** — FastAPI service exposing a REST API, backed by Postgres and
  Redis, with a worker process for background/async jobs.
- **frontend** — Next.js (App Router) single-page dashboard that talks to the
  backend API.
- **infrastructure** — deployment / IaC assets (placeholder for now; local
  dev infra is defined in the root `docker-compose.yml`).

## Stack

- Backend: Python 3.12+, FastAPI, Pydantic, Uvicorn, pytest
- Database: PostgreSQL, SQLAlchemy 2.x (async, asyncpg), Alembic
- Frontend: Next.js, TypeScript, Tailwind CSS
- Cache/Queue: Redis
- Infra (local): Docker Compose

## Directory Structure

```
/
├── backend/
│   ├── app/
│   │   ├── api/            # route definitions (health, partners)
│   │   ├── core/            # config, settings
│   │   ├── db/               # SQLAlchemy declarative base, async engine/session, get_db
│   │   ├── models/            # SQLAlchemy models + enums (Partner, Source, Video, ProcessingJob, Publication)
│   │   ├── schemas/            # Pydantic request/response schemas
│   │   ├── repositories/        # data-access functions per model
│   │   ├── services/             # business logic, called from API routes
│   │   ├── providers/             # social platform provider abstraction
│   │   │   └── social/             # base contract + instagram/tiktok/facebook + registry
│   │   ├── workers/                # background/async job definitions (Celery tasks)
│   │   ├── storage/                 # storage access layer
│   │   └── main.py                  # FastAPI app entry point
│   ├── alembic/                      # migration environment + versions/
│   ├── alembic.ini
│   ├── tests/
│   └── requirements.txt
├── frontend/              # Next.js + TypeScript + Tailwind app
├── infrastructure/        # deployment / IaC (placeholder)
├── docs/                  # documentation
├── scripts/                # dev/ops scripts
├── storage/                # local media storage (gitignored contents)
├── .env.example
├── docker-compose.yml
└── README.md
```

## Development Commands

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

Full stack (Docker):

```bash
docker compose up --build
```

Database migrations (from `backend/`, with `DATABASE_URL` set — the compose
service reads it from `.env`; running from the host, point it at
`localhost` instead of the `postgres` service name):

```bash
alembic upgrade head       # apply all migrations
alembic downgrade -1        # roll back one revision
alembic revision --autogenerate -m "message"   # generate a new migration
```

## Testing Commands

Backend (runs against real PostgreSQL, never SQLite — see
`backend/tests/conftest.py`; a dedicated `<db>_test` database is created and
migrated automatically):

```bash
cd backend
pytest
# or, against the Docker Postgres service:
docker compose up -d postgres
docker compose exec backend pytest
```

Frontend:

```bash
cd frontend
npm run build
npm run lint
```

## Git Workflow

Branching model:

```
main        → protected, always deployable, never committed to directly
  └─ develop  → integration branch for completed features
       └─ feature/*  → one branch per unit of work, branched from develop
```

Rules:

- `main` is never modified directly.
- All work happens on `feature/*` branches created from `develop`.
- A feature branch must be fully committed (clean working tree) before it is
  opened for review or merged into `develop`.
- `develop` is merged into `main` only at release points.
- No force pushes, no branch deletions, no direct merges without review.

## Security Rules

- Never commit real secrets, API keys, or credentials. Use `.env` (gitignored)
  for local values; `.env.example` documents variable names only.
- Never commit `.env`, database dumps, or files under `storage/`.
- Social media / AI provider credentials are placeholders until the relevant
  integration milestone is implemented.
- Validate and sanitize all external input at API boundaries once endpoints
  exist.

## Current Milestone / Status

**Milestone 4 — Social Sources & Content Ingestion Foundation**
(branch: `feature/content-ingestion`)

- Milestones 1–3 (project bootstrap, Docker infrastructure, database
  foundation — commit `903f9a7`) are complete and merged into `develop`.
- No database schema changes in this milestone — the Milestone 3 `Source`/
  `Video` models already covered everything discovery/ingestion needs.
- **Provider abstraction** (`app/providers/social/`): a `SocialProvider`
  contract (`validate_source`, `fetch_source_metadata`, `discover_videos`,
  `fetch_video_metadata`) with one implementation per platform (Instagram,
  TikTok, Facebook), selected via `providers/social/registry.py`. URL
  validation is genuinely implemented and tested for all three platforms;
  `discover_videos`/metadata fetching raise `ProviderNotImplementedError`
  for all three — no real platform integration is authorized or
  implemented yet. `POST /api/v1/sources/{id}/ingest` against a real
  source returns `501 Not Implemented`, never fake data.
- **URL normalization** (`app/services/url_normalization.py`): pure,
  framework-independent validation/normalization for Instagram/TikTok/
  Facebook profile URLs (strips `www.`, trailing slashes, tracking query
  params; rejects unsupported forms with a specific error).
- **Source management**: `source_service.py` (moved out of
  `partner_service.py`, which now only owns Partner logic) — create, list,
  get, update (URL/`is_active`) for sources, validated through the
  provider layer.
- **Ingestion service** (`app/services/ingestion_service.py`): orchestrates
  load Source → resolve provider → discover → deduplicate
  (`source_id + external_id`, enforced at the DB level too, with an
  `IntegrityError` safety net for races) → persist `Video` rows → return
  an `IngestionSummary`. Fully tested via an in-test fake provider (never
  shipped in application code) since discovery has no real implementation
  to exercise yet.
- **Background jobs**: a minimal Celery task
  (`app/workers/ingestion_tasks.py`, `app.workers.ingest_source`) wraps the
  ingestion service as an extension point. Not wired into the API — the
  ingest endpoint still runs synchronously; no scheduling/cron was built.
- Endpoints added: `GET /api/v1/partners/{id}/sources`,
  `GET /api/v1/sources/{id}`, `PATCH /api/v1/sources/{id}`,
  `POST /api/v1/sources/{id}/ingest`.
- No real scraping/downloading, video processing, AI, automatic
  publishing, scheduling, or authentication have been implemented. These
  are scoped to future milestones.
