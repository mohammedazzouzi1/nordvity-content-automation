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
│   │   │   └── social/             # base contract + instagram/tiktok/facebook + registry + instagram_client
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

Opt-in `integration` tests (require real, explicitly-set credentials — e.g.
the live Instagram Business Discovery check) are excluded by default
(`pytest.ini`'s `addopts = -m "not integration"`) and must be run
explicitly: `pytest -m integration`.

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

**Milestone 5 — Real Instagram Content Discovery**
(branch: `feature/instagram-discovery`, based on the unmerged
`feature/content-ingestion`)

- Milestones 1–3 (commit `903f9a7`) are merged into `develop`. Milestones
  4 (`feature/content-ingestion`, latest `ff4d55e`) and 5 are feature
  branches not yet merged into `develop`.
- No database schema changes — the Milestone 3 `Source`/`Video` models
  already covered everything a real integration needs (Instagram media
  `permalink` → `Video.source_url`, media `id` → `Video.external_id`).
- **Real Instagram integration**, scoped to what Meta's Business Discovery
  API actually supports: our own connected Instagram professional account
  can look up another **public Business or Creator** account's media by
  username, without that account authorizing us. **Personal Instagram
  accounts have no official discovery path at all** — sources pointing at
  one fail with a clear `422 ProviderAccountIneligibleError`, never
  silently return nothing or fake data. `fetch_video_metadata` has no
  supported implementation (Meta's API refuses direct single-media-object
  reads for accounts we don't own) and keeps raising
  `ProviderNotImplementedError`, citing this explicitly.
  - `app/providers/social/instagram_client.py` — isolated HTTP adapter
    (httpx) owning the Graph API request, pagination (bounded
    `page_size`/`max_pages`, never unbounded), and mapping HTTP/Graph
    error responses to provider exceptions. Never logs or echoes the
    access token.
  - `app/providers/social/instagram.py` — maps raw Business Discovery
    dicts to `DiscoveredVideo`/`SourceMetadata`; only `media_type ==
    "VIDEO"` counts as a video (images/carousels ignored, not fabricated
    into fake videos); a video-typed item with a missing id/permalink is
    deliberately *not* dropped — it's passed through so
    `ingestion_service`'s existing validity check counts it as `failed`.
  - New config: `INSTAGRAM_ACCESS_TOKEN`, `INSTAGRAM_BUSINESS_ACCOUNT_ID`,
    `INSTAGRAM_API_VERSION` (`app/core/config.py`, `.env.example`). Missing
    credentials fail clearly (`500`) rather than silently no-oping;
    obtaining them is an out-of-band Meta setup step, not built by this
    app.
  - Extended the provider error taxonomy (`providers/social/base.py`,
    additive): `ProviderConfigurationError` (500), `ProviderAuthenticationError`
    (502), `ProviderAccountIneligibleError` (422) — mapped in
    `ingestion_service.py` alongside the existing `ProviderNotImplementedError`
    (501) / `ProviderUnavailableError` (503) / `ProviderDataError` (502).
- TikTok and Facebook are unchanged from Milestone 4 — still
  `ProviderNotImplementedError` / `501` for everything beyond URL
  validation.
- Tests: 47 new tests (client, provider, ingestion, API, security), all
  mocking HTTP via `httpx.MockTransport` — no test depends on Instagram
  being online. A separate opt-in `pytest -m integration` test
  (`tests/test_instagram_live.py`) exists for manual, credential-gated
  live verification only, and is excluded from the default run.
- Explicitly NOT implemented: arbitrary/personal-account discovery (not
  possible via any authorized API — see above), TikTok/Facebook discovery,
  video downloading, processing, publishing, AI, scheduling, or an
  authentication system for Nordvity itself.
