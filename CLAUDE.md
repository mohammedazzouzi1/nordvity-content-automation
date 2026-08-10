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

**Milestone 5 — Real Instagram Content Discovery (via scraping)**
(branch: `feature/instagram-discovery`, based on the unmerged
`feature/content-ingestion`)

- Milestones 1–3 (commit `903f9a7`) are merged into `develop`. Milestones
  4 (`feature/content-ingestion`, latest `ff4d55e`) and 5 are feature
  branches not yet merged into `develop`.
- No database schema changes — the Milestone 3 `Source`/`Video` models
  already covered everything a real integration needs (Instagram post
  permalink → `Video.source_url`, post id → `Video.external_id`).
- **Product decision (superseding the milestone's original Business
  Discovery API approach): Instagram discovery currently uses web
  scraping of explicitly, manually configured public profile URLs, not
  Meta's official API.** The `Source` row is the sole source of truth for
  which account gets ingested — there is no search, hashtag, or
  suggested-account discovery, and none is planned on the scraping path.
  A future dashboard will add UI for managing Sources; the account-source-
  of-truth model doesn't change when that lands.
  - `app/providers/social/instagram_scraping_client.py` —
    `InstagramScrapingClient`, the current discovery client. Issues a
    single unauthenticated `GET` to the given username's public profile
    page and parses the `window._sharedData` JSON Instagram embeds in the
    page. No login, session cookies, proxy rotation, CAPTCHA solving, or
    fingerprint spoofing; a login-wall redirect, block, or rate limit
    fails cleanly (`ProviderUnavailableError`/`ProviderDataError`) rather
    than being worked around. Private accounts raise
    `ProviderAccountIneligibleError` (422) — only public profiles are
    scraped. Returns raw dicts in the same shape
    (`id`/`media_type`/`permalink`/`caption`/`timestamp`) the retained API
    client uses, so `InstagramProvider`'s mapping logic is shared
    unchanged by both. Only reads the first page of posts embedded on the
    profile page — no further pagination against internal endpoints
    (accepted limitation, not an oversight).
  - `app/providers/social/instagram.py` — `InstagramProvider` now
    defaults its client to `InstagramScrapingClient` (previously
    `InstagramClient`). Accepts any client satisfying the
    `InstagramDiscoveryClient` structural `Protocol` (`get_account`,
    `get_media`), so a future milestone can switch back to the API client
    via `InstagramProvider(client=InstagramClient(...))` without touching
    `ingestion_service` or the database layer. Media-eligibility mapping
    (`_to_discovered_video`) is unchanged: only `media_type == "VIDEO"`
    counts as a video (images/carousels ignored, not fabricated into fake
    videos); a video-typed item with a missing id/permalink is
    deliberately *not* dropped — it's passed through so
    `ingestion_service`'s existing validity check counts it as `failed`.
  - `app/providers/social/instagram_client.py` (`InstagramClient`, the
    Business Discovery API adapter) is **retained, unchanged, fully
    tested, and isolated — but not used by the current discovery flow**.
    Kept as the future API-based implementation option; do not invest
    further work making it the primary discovery mechanism for this
    milestone.
  - `INSTAGRAM_ACCESS_TOKEN` / `INSTAGRAM_BUSINESS_ACCOUNT_ID` /
    `INSTAGRAM_API_VERSION` (`app/core/config.py`, `.env.example`) remain
    defined for that future API path only; scraping needs no credentials
    and is never blocked on their absence.
  - Existing provider error taxonomy (`providers/social/base.py`) reused
    as-is by the scraping client — no new error types were needed:
    `ProviderAccountIneligibleError` (422, private accounts),
    `ProviderDataError` (502, malformed/unexpected page data),
    `ProviderUnavailableError` (503, network failure/timeout/login-wall/
    rate-limit/block).
- TikTok and Facebook are unchanged from Milestone 4 — still
  `ProviderNotImplementedError` / `501` for everything beyond URL
  validation.
- Tests: scraping client, provider, and ingestion tests rewritten to mock
  HTTP responses as scraped profile-page HTML (`httpx.MockTransport`) —
  no test depends on Instagram being online, and none relies on any
  authentication/anti-bot bypass mechanism (there is none in the client to
  exercise). Coverage includes: only the configured Source account is ever
  requested, video-only posts map to `DiscoveredVideo`, image-only posts
  are ignored, malformed/incomplete scraped items are never fabricated
  into fake videos, repeated ingestion stays idempotent, and scraper
  network/block failures map through the existing provider error model.
  The retained `InstagramClient` (API) keeps its own independent test
  coverage. A separate opt-in `pytest -m integration` test
  (`tests/test_instagram_live.py`) exists for manual, credential-gated
  live verification of that retained API path only, and is excluded from
  the default run.
- Explicitly NOT implemented: any random/search/hashtag/suggested-account
  discovery (never planned — accounts are always manually configured),
  API-based discovery (retained but not wired in as default), further
  pagination beyond a scraped profile page's first batch of posts,
  TikTok/Facebook discovery, video downloading, processing, publishing,
  AI, scheduling, or an authentication system for Nordvity itself.
