# Nordvity Content Automation

## Purpose

Nordvity Content Automation is a platform for automating social media content
workflows — from sourcing and processing content to publishing across
platforms, with AI assistance along the way.

## Current Status

**MVP under active development.** Completed so far: project bootstrap
(Milestone 1), local Docker infrastructure (Milestone 2), a database
foundation (Milestone 3), a social sources & content ingestion foundation
(Milestone 4), real Instagram content discovery (Milestone 5), a video
download pipeline (Milestone 6), human review (Milestone 7), async
download/ingestion via Celery (Milestones 8–9), a Next.js operator
dashboard (Milestone 10), and AI content filtering (Milestone 11) —
source management, a provider abstraction for Instagram/TikTok/Facebook,
URL validation/normalization, a discovery service that persists
deduplicated `Video` rows, a real Instagram integration that **scrapes
the public profile pages of explicitly, manually configured Sources**
(product decision — see "Social Sources & Content Ingestion" below), an
async download service that fetches an already-discovered video's file
and stores it locally (see "Video Download Pipeline" below), and an AI
filtering stage that evaluates a downloaded video's actual frames (not
just its caption) via the Anthropic API and feeds — never bypasses — the
human review queue (see "AI Content Filtering" below). **Video
transformation and publishing have not been implemented yet, and
TikTok/Facebook discovery/download/filtering is still not implemented**
— see the relevant sections below for exactly what's real, including how
Instagram accounts are selected and an important limitation on private
accounts. No authentication or analytics either.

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
│   │   ├── api/             # route definitions (health, partners, sources, videos)
│   │   ├── core/             # config, settings
│   │   ├── db/                 # SQLAlchemy declarative base, async engine/session, get_db
│   │   ├── models/              # SQLAlchemy models + enums
│   │   ├── schemas/              # Pydantic schemas
│   │   ├── repositories/          # data-access functions per model
│   │   ├── services/               # business logic (ingestion, download, ...)
│   │   ├── providers/               # social + AI provider abstractions
│   │   │   ├── social/                # base contract + instagram/tiktok/facebook + registry + instagram_scraping_client (current) + instagram_client (future API adapter)
│   │   │   └── ai/                    # base contract + anthropic_provider (current) + registry
│   │   ├── workers/                  # background jobs / Celery tasks (ingestion, download, AI filter)
│   │   ├── storage/                   # local video file storage (local_storage.py)
│   │   ├── media/                     # ffmpeg-based frame extraction for AI filtering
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

## Partenaires autorisés

Avant toute automatisation du téléchargement de contenu depuis un compte
partenaire (voir "Video Download Pipeline" / Jalon 2 du sprint
growth-hacking), un accord — même informel — doit exister avec ce
partenaire autorisant Nordvity à réutiliser ses vidéos. Statut par
partenaire :

| Partenaire | Statut de l'accord | Confirmé le | Confirmé par |
|---|---|---|---|
| TODO: nom du partenaire non fourni | Accord confirmé (nature — oral/email/contrat — non précisée) | TODO: date non fournie | TODO: personne/rôle non fourni |

> Cette entrée a été créée sur confirmation verbale qu'un accord existe,
> mais le nom du partenaire, la nature exacte de l'accord, la date et la
> personne l'ayant confirmé n'ont pas encore été communiqués. À compléter
> avant de considérer le Jalon 2 (téléchargement automatique) comme
> couvert pour ce partenaire.

## Social Sources & Content Ingestion

**Conceptual workflow:** `Partner → Source → discover videos → download →
filter/process → publish`. Milestones 4–5 build the "discover videos" step;
Milestone 6 builds "download" (see "Video Download Pipeline" below).

**Provider abstraction** (`backend/app/providers/social/`) — a
`SocialProvider` contract (`validate_source`, `fetch_source_metadata`,
`discover_videos`, `fetch_video_metadata`, `get_video_download_url`)
implemented once per platform (Instagram, TikTok, Facebook), selected via
`providers/social/registry.py`. This is the only seam that's allowed to
know how a platform's URLs/content are shaped — API routes never talk to
providers or the database directly (`API → service → provider →
repository`).

**What's real vs. not, per provider:**

| Capability | Instagram | TikTok / Facebook |
|---|---|---|
| Source URL validation/normalization | ✅ | ✅ |
| `discover_videos` | ✅ via scraping, manually-configured accounts only — see below | ❌ `ProviderNotImplementedError` |
| `fetch_source_metadata` | ✅ via scraping — see below | ❌ `ProviderNotImplementedError` |
| `fetch_video_metadata` | ❌ *(no single-post fetch on either path — see below)* | ❌ `ProviderNotImplementedError` |
| `get_video_download_url` | ✅ via scraping only (not the retained API client) — see "Video Download Pipeline" | ❌ `ProviderNotImplementedError` |

### Instagram: what's actually discoverable

**Product decision: Instagram discovery currently uses web scraping, not
Meta's official API.** `InstagramProvider`
(`backend/app/providers/social/instagram.py`) delegates to
`InstagramScrapingClient`
(`backend/app/providers/social/instagram_scraping_client.py`) by default:

- **Accounts to scrape are always manually, explicitly configured** — the
  `Source` row (created via `POST /partners/{id}/sources`) is the sole
  source of truth for which Instagram profile gets ingested. There is no
  search, hashtag, or "suggested account" discovery anywhere in this
  codebase, and none is planned for scraping — a future dashboard will add
  a UI for managing these Sources, but the underlying account-selection
  model doesn't change.
- The client issues a single, plain, unauthenticated `GET` to the public
  profile page for that Source's username and parses whatever post data
  Instagram embeds in the page. **No login, no session cookies, no proxy
  rotation, no CAPTCHA solving, no fingerprint spoofing.** If Instagram
  responds with a login wall, a block, or a rate limit, the client fails
  cleanly (`ProviderUnavailableError`/`ProviderDataError`) rather than
  attempting to work around it.
- **Private accounts are not eligible.** Only public profiles can be
  scraped; a Source pointing at a private account fails with a clear `422`
  (`ProviderAccountIneligibleError`), never silently returning nothing or
  fake data.
- Only genuine video posts are treated as videos; image posts and
  carousels are ignored (not counted as failures) — the same conservative
  rule Instagram's data itself doesn't resolve unambiguously either way.
- Only the first page of recent posts embedded in the profile page is read
  (no further pagination against internal endpoints) — an accepted
  limitation of scraping the public page, not an oversight.
- A single media object cannot be fetched on its own; `fetch_video_metadata`
  has no implementation on this path and always raises
  `ProviderNotImplementedError`.

Meta's official **Business Discovery API**
(`backend/app/providers/social/instagram_client.py`, `InstagramClient`) is
kept fully implemented, isolated, and independently tested, but is **not**
used by the current discovery flow. It remains a drop-in replacement for a
future milestone — `InstagramProvider(client=InstagramClient(...))` — since
both clients return the same raw item shape; switching would not require
changing `ingestion_service` or the database layer. See
`INSTAGRAM_ACCESS_TOKEN` / `INSTAGRAM_BUSINESS_ACCOUNT_ID` /
`INSTAGRAM_API_VERSION` in `.env.example` for that future path's
configuration — none of it is required today.

**Error mapping** (`backend/app/services/ingestion_service.py`):

| Condition | HTTP status |
|---|---|
| Source/Partner not found | 404 |
| Source inactive | 409 |
| Invalid source URL | 422 |
| Account not eligible for discovery (e.g. private account) | 422 |
| Instagram rejected our credentials *(future API path only)* | 502 |
| Malformed/unexpected upstream data | 502 |
| Rate limited / blocked / temporary upstream outage | 503 |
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
(`httpx.MockTransport`) — nothing in the default test run accesses real
Instagram, and none of the scraping tests use any login/session/proxy
bypass mechanism (there is none in the client to test). A real, opt-in,
credential-gated live check exists for manual verification of the
*retained future API path only* (`InstagramClient`, not the current
scraping path):

```bash
# Never runs as part of a normal `pytest` run (excluded by pytest.ini).
INSTAGRAM_ACCESS_TOKEN=... INSTAGRAM_BUSINESS_ACCOUNT_ID=... INSTAGRAM_LIVE_TEST_USERNAME=... \
  pytest -m integration tests/test_instagram_live.py
```

## Video Download Pipeline

Given an already-discovered `Video` row (`status=DISCOVERED`), fetches the
real video file and stores it locally, so a later milestone can
filter/review it before republishing. This is the "download" step of the
`discover → download → filter/process → publish` flow — filtering/review,
AI, and publishing are not built yet.

**Endpoint:** `POST /api/v1/videos/{video_id}/download` (`backend/app/api/videos.py`)
runs synchronously in the request (same as `POST /sources/{id}/ingest`)
and returns the updated `Video` (`VideoRead` schema). Re-downloading an
already-`DOWNLOADED` video is a no-op — it returns the existing row without
re-fetching. There is no video-listing endpoint yet; that belongs to the
next ("filter/review") milestone.

**How the file URL is resolved:** `SocialProvider.get_video_download_url`
is resolved **on demand, never persisted** — platform CDN URLs are
typically short-lived/signed, so caching one on the `Video` row would go
stale. For Instagram, `InstagramScrapingClient.get_video_download_url`
issues one more plain, unauthenticated `GET` — this time at the post's own
permalink page — and extracts the `video_url` Instagram embeds in that
page's data for public video posts. Same posture as profile scraping: no
login, cookies, proxy rotation, or CAPTCHA solving; a non-video post is a
controlled `ProviderDataError`, not a guess. This capability is **not**
available on the retained Business Discovery API client
(`InstagramClient`) — `InstagramProvider` only delegates to it when the
scraping client is in use, and raises `ProviderNotImplementedError`
otherwise.

**Storage** (`backend/app/storage/local_storage.py`) — pure filesystem
layer, no network code. Files land at
`{STORAGE_PATH}/{platform}/{source_external_id}/{video_id}.{ext}`
(`STORAGE_PATH` from `.env.example`, mounted into the `backend`/`worker`
containers via `docker-compose.yml`). Bytes are streamed to a temp file,
hashed (sha256) and sized while writing, then atomically renamed into
place — a crash mid-download never leaves a partial file where a real one
is expected. `duration_seconds` is deliberately left unset; extracting it
needs `ffprobe`/a new dependency, out of scope for this milestone.

**Download service** (`backend/app/services/download_service.py`)
orchestrates: load `Video` + `Source` → short-circuit if already
downloaded → resolve provider → resolve the download URL → stream the file
itself (a platform-agnostic CDN fetch — not provider-specific logic) →
persist `local_path`/`checksum`/`file_size_bytes`/`status=DOWNLOADED`.
Every attempt is tracked via a `ProcessingJob(job_type=DOWNLOAD)`
(`backend/app/repositories/processing_job_repository.py`), marked
running/completed/failed with an `error_message` on failure.

**Error mapping** (same ladder `ingestion_service` uses, applied here too):

| Condition | HTTP status |
|---|---|
| Video not found | 404 |
| No download capability for this platform/client (TikTok/Facebook, or Instagram's retained API client) | 501 |
| Malformed/unexpected post data, or the download itself failed with a 4xx | 502 |
| Video file host rate-limited, errored (5xx), or was unreachable/timed out | 503 |

**Background jobs:** `app/workers/download_tasks.py` mirrors
`ingestion_tasks.py` — a minimal Celery task
(`app.workers.download_video`) wrapping the download service, not yet
wired into the API (the endpoint still runs synchronously). Extension
point for a future async milestone, added now only because Celery/Redis
infrastructure already exists.

**Testing:** `tests/test_storage.py` (filesystem, under pytest's
`tmp_path`, never the real repo `storage/` directory),
`tests/test_download_service.py` (real provider/repositories/DB, HTTP
mocked via `httpx.MockTransport`), and `tests/test_videos_api.py` (full
`TestClient` run, transports and `STORAGE_PATH` monkeypatched) — no test
touches real Instagram, the real filesystem outside `tmp_path`, or any
login/session/proxy bypass mechanism.

## AI Content Filtering

Given an already-`DOWNLOADED` `Video`, evaluates whether it's suitable for
Nordvity to republish, then feeds — never bypasses — the human review
stage below. This is the "AI filtering" step of the `discover → download →
AI filter → review → process → publish` flow.

**Endpoint:** `POST /api/v1/videos/{video_id}/filter`
(`backend/app/api/videos.py`) enqueues a `ProcessingJob(job_type=filter)`
and always returns `202` (same reasoning as `POST /sources/{id}/ingest` —
there's no "already have the result" case; re-filtering is always
legitimate). `GET /api/v1/videos/{video_id}/ai-evaluations` lists every
past evaluation for a video, most-recent-first; `VideoRead.
latest_ai_evaluation` surfaces the newest one directly so the review queue
and dashboard don't need an extra fetch per video.

**How evaluation works:** a handful of still frames are sampled evenly
through the video's duration via `ffmpeg`/`ffprobe`
(`backend/app/media/frame_extraction.py`) and sent, together with the
video's caption, to an AI provider — genuinely visual, not a guess from
caption text alone, since "quality" and "brand suitability" can't be
honestly judged from a caption. `backend/app/providers/ai/` defines a
provider-agnostic `AIProvider` contract (mirroring
`app/providers/social/`'s shape); `AnthropicAIProvider` is the only
implementation today, using Claude's vision + tool-use to return a
structured result: a `decision` (`approved`/`rejected`/`review_required`),
a `confidence`, four 0–1 scores (relevance/quality/brand suitability/
content suitability), and a short `reasoning`. The brand/content criteria
sent in every prompt are configurable via `AI_FILTER_BRAND_CRITERIA`, not
hardcoded.

**AI never bypasses human review.** If the model's own confidence falls
below `AI_FILTER_CONFIDENCE_THRESHOLD` (default `0.6`), the decision is
deterministically overridden to `review_required`. Whatever the outcome,
`Video.status` only ever moves to one of `ai_approved` / `ai_rejected` /
`ai_review_required` / `ai_failed` — a human still has to accept/reject
via the existing `POST /videos/{id}/accept` / `.../reject` endpoints,
which accept a video from any of those four statuses (as well as directly
from `downloaded`, if AI filtering was skipped) exactly as they already
accepted `downloaded`/`accepted`/`rejected`.

**Requirements:** `ffmpeg`/`ffprobe` (a system dependency, installed in
the `backend`/`worker` Docker images via `apt-get`; install separately for
host-based Option B dev, or point `FFMPEG_BINARY_PATH`/
`FFPROBE_BINARY_PATH` at them) and `ANTHROPIC_API_KEY` (get one at
https://console.anthropic.com/ — without it, filtering enqueues normally
but the job fails cleanly with `AIProviderConfigurationError`, the same
failure shape as a missing Instagram Business Discovery credential).

**Testing:** frame extraction and the AI-filter-service tests that reach
it run against a real, tiny `ffmpeg`-synthesized test video under
`tmp_path` (skipped, not faked, if `ffmpeg`/`ffprobe` aren't available —
always true in CI/Docker); the AI vendor call itself is always mocked at
the HTTP transport level (`httpx.MockTransport`), same as every social
provider test — no test spends real API credits or touches the network.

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
