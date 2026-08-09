# Nordvity Content Automation

## Purpose

Nordvity Content Automation is a platform for automating social media content
workflows — from sourcing and processing content to publishing across
platforms, with AI assistance along the way.

## Current Status

**MVP under active development.** Completed so far: project bootstrap
(Milestone 1), local Docker infrastructure (Milestone 2), a database
foundation (Milestone 3), a social sources & content ingestion foundation
(Milestone 4), and real Instagram content discovery (Milestone 5) — source
management, a provider abstraction for Instagram/TikTok/Facebook, URL
validation/normalization, a discovery service that persists deduplicated
`Video` rows, and a real (scope-limited) Instagram integration via Meta's
Business Discovery API. **No downloading, video processing, or publishing
has been implemented yet, and TikTok/Facebook discovery is still not
implemented** — see "Social Sources & Content Ingestion" below for exactly
what that means, including an important limitation on which Instagram
accounts are actually discoverable. No authentication, AI, or analytics
either.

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
│   │   │   └── social/               # base contract + instagram/tiktok/facebook + registry + instagram_client (Business Discovery HTTP adapter)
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

The default run excludes opt-in `integration` tests (e.g. the live
Instagram check — see "Social Sources & Content Ingestion" below), which
require real credentials and are never run automatically.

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
filter/process → publish`. Milestones 4–5 build the "discover videos" step.

**Provider abstraction** (`backend/app/providers/social/`) — a
`SocialProvider` contract (`validate_source`, `fetch_source_metadata`,
`discover_videos`, `fetch_video_metadata`) implemented once per platform
(Instagram, TikTok, Facebook), selected via `providers/social/registry.py`.
This is the only seam that's allowed to know how a platform's URLs/content
are shaped — API routes never talk to providers or the database directly
(`API → service → provider → repository`).

**What's real vs. not, per provider:**

| Capability | Instagram | TikTok / Facebook |
|---|---|---|
| Source URL validation/normalization | ✅ | ✅ |
| `discover_videos` | ✅ (scope-limited — see below) | ❌ `ProviderNotImplementedError` |
| `fetch_source_metadata` | ✅ (scope-limited — see below) | ❌ `ProviderNotImplementedError` |
| `fetch_video_metadata` | ❌ *(no supported API path — see below)* | ❌ `ProviderNotImplementedError` |

### Instagram: what's actually discoverable

Instagram discovery uses Meta's **Business Discovery API**
(`backend/app/providers/social/instagram_client.py`), which lets our own
connected Instagram professional account look up another account's public
data by username, **without that account authorizing our app**. This is
real and works — but only under real, non-negotiable platform limits:

- **Only public Business or Creator Instagram accounts are discoverable.**
  Personal (regular) public accounts have **no official discovery API at
  all** — Meta's platform simply doesn't expose one. Ingesting a Source
  pointing at a personal account fails with a clear `422` error
  (`ProviderAccountIneligibleError`) — it does not silently return nothing
  or fake data.
- A single media object cannot be fetched directly for an account we don't
  own (`fetch_video_metadata` has no supported implementation and always
  raises `ProviderNotImplementedError`, citing this) — only the bulk
  `discover_videos` path (Business Discovery's nested media expansion)
  works.
- Only `media_type == "VIDEO"` items are treated as videos. Images and
  carousel albums are ignored (not counted as failures) — we can't
  reliably tell whether a carousel contains video children at this API
  depth, so we don't guess.
- Pagination is bounded (`page_size`/`max_pages`, safe defaults), never
  unbounded.

**Put plainly: arbitrary public-account discovery is NOT implemented,
because the authorized API does not provide that capability under the
configured access model.** Only public Business/Creator accounts are
reachable. Building broader discovery would require unauthorized
scraping, which this project does not do.

**Configuration** — required to ingest any Instagram source (see
`.env.example`):

```
INSTAGRAM_ACCESS_TOKEN=            # our own connected IG account's access token
INSTAGRAM_BUSINESS_ACCOUNT_ID=     # our own connected IG account's user ID
INSTAGRAM_API_VERSION=v21.0        # Graph API version (override if Meta deprecates this one)
```

Both must be obtained out-of-band via Meta's Facebook Login for Business
setup — this app does not perform that OAuth flow. Without both set,
ingesting an Instagram source fails with a controlled `500` configuration
error, never silently no-ops.

**Error mapping** (`backend/app/services/ingestion_service.py`):

| Condition | HTTP status |
|---|---|
| Source/Partner not found | 404 |
| Source inactive | 409 |
| Invalid source URL | 422 |
| Account not eligible for discovery (e.g. personal account) | 422 |
| Our own credentials missing | 500 |
| Instagram rejected our credentials (invalid/expired token, permission denied) | 502 |
| Malformed upstream data | 502 |
| Rate limited / temporary upstream outage | 503 |
| No real integration for this platform (TikTok/Facebook) | 501 |

**URL normalization** (`backend/app/services/url_normalization.py`) — pure,
framework-independent validation for Instagram/TikTok/Facebook profile
URLs: strips `www.`, trailing slashes, and tracking/query parameters;
rejects unsupported URL forms (e.g. individual post URLs, non-profile
pages) with a specific error rather than guessing.

**Ingestion service** (`backend/app/services/ingestion_service.py`)
orchestrates: load Source → resolve provider → require `is_active` →
`discover_videos` → deduplicate against existing `Video` rows
(`source_id + external_id`, enforced at the database level too, with an
`IntegrityError` safety net for races) → persist new videos → return a
summary (`discovered`/`created`/`duplicates`/`failed` counts). Repeated
ingestion of the same content is idempotent — it never creates duplicates.

**Background jobs:** `app/workers/ingestion_tasks.py` adds a minimal Celery
task (`app.workers.ingest_source`) wrapping the ingestion service, since
Redis/Celery infrastructure already exists from Milestone 2. It is **not**
wired into the API yet — `POST /sources/{id}/ingest` still runs
synchronously. The task is the extension point for a future
scheduler/async execution milestone.

**Testing:** all normal tests mock HTTP at the transport level
(`httpx.MockTransport`) — nothing depends on Instagram being online. A
real, opt-in, credential-gated live check exists for manual verification
only:

```bash
# Never runs as part of a normal `pytest` run (excluded by pytest.ini).
INSTAGRAM_ACCESS_TOKEN=... INSTAGRAM_BUSINESS_ACCOUNT_ID=... INSTAGRAM_LIVE_TEST_USERNAME=... \
  pytest -m integration tests/test_instagram_live.py
```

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
