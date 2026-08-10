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

**Milestone 8 — Async Video Download via Celery**
(branch: `feature/instagram-discovery`)

- Wires `POST /api/v1/videos/{id}/download` onto the existing (previously
  inert) Celery worker instead of blocking the request: it now enqueues a
  job and returns immediately, and a new endpoint lets a caller poll for
  completion. Both `ingestion_tasks.py` (Milestone 4) and
  `download_tasks.py` (Milestone 6) had explicitly said "not wired into
  any endpoint yet... this task is the extension point for running
  [it] asynchronously... added now only because Celery/Redis
  infrastructure already exists" — this milestone makes good on that for
  download only (ingestion discovers many videos per call and doesn't map
  onto the single-`video_id` `ProcessingJob` model without a schema
  change, so it stays synchronous). Fixed a latent gap along the way:
  `celery_app.py`'s `include` list never listed `download_tasks`, so the
  real worker process didn't even know that task existed before this.
- `app/services/download_service.py` split `download_video` into
  `enqueue_download` (the fast synchronous half a request handles: 404
  lookup, idempotency/in-flight checks, create `ProcessingJob(DOWNLOAD,
  PENDING)`, set video `status=QUEUED` — reusing an enum member that had
  never been set by any code before this — then
  `celery_app.send_task("app.workers.download_video", kwargs=...)`) and
  `execute_download` (the old function's fetch/store tail, unchanged
  logic, now re-loading `video`/`job` fresh by id since it runs in a
  separate worker process). `send_task` is called **by task name string**,
  not by importing `download_tasks` and calling `.delay()` — that module
  already imports this one to run the work, so importing it back here
  would be circular; `send_task` is the standard Celery pattern for this
  exact shape of problem.
- Idempotency broadened from just `DOWNLOADED` to `DOWNLOADED`/`ACCEPTED`/
  `REJECTED` (all three imply a file already exists on disk, since
  Milestone 7 only reaches the latter two from `DOWNLOADED`) — fixes a
  latent gap in the original Milestone 6 check, where re-POSTing download
  on an already-reviewed video would have silently re-downloaded and
  changed its checksum without resetting the review decision. A second
  guard no-ops (no duplicate job) when a video is already `QUEUED`/
  `DOWNLOADING`. If `send_task` itself fails (broker unreachable), the
  already-committed job and video are marked `FAILED` with the error
  recorded rather than leaving a job stuck in `PENDING` forever, and the
  request gets a `503`.
- `POST /videos/{id}/download` now returns `200` only for the true no-op
  case (file already on disk); everything else — freshly queued or
  already in flight — is `202`, same `VideoRead` body/schema as before
  (its `status` field tells the caller which case it was, e.g. `queued`).
- New `GET /api/v1/videos/{id}/jobs` (`app/schemas/processing_job.py`'s
  new `ProcessingJobRead`, most-recent-first) lets a caller see *why* a
  download failed (`error_message`) — reuses the `Video.processing_jobs`
  relationship set up back in Milestone 3 (`lazy="selectin"`, so it's
  already loaded, no new repository query needed) rather than adding a
  flat `/processing-jobs/{id}` endpoint, since the client never needs a
  bare job id up front. `processing_job_repository.get_by_id` (new) is
  used internally by `execute_download` to re-load the job in the worker.
- `execute_download` still raises `HTTPException` on provider errors even
  though it now runs inside a Celery task with no HTTP request behind
  it — kept for consistency with `ingestion_tasks.py`'s identical,
  already-established convention. The job's `error_message`/`FAILED`
  status (persisted before the exception is raised) is what a caller
  polling asynchronously actually sees; the exception only affects
  Celery's own success/failure bookkeeping.
- Tests never touch a real Celery worker or Redis broker: every path
  either monkeypatches `celery_app.send_task` or calls a task's `.run(...)`
  directly (Celery's synchronous escape hatch), matching
  `test_ingestion_task.py`'s existing precedent exactly.
  `tests/test_download_service.py` was rewritten around the
  `enqueue_download`/`execute_download` split; new
  `tests/test_download_tasks.py` mirrors `test_ingestion_task.py` for the
  download task; `tests/test_videos_api.py`'s full-flow download test now
  asserts `202` at enqueue time and separately runs `execute_download`
  in-process to simulate the worker, plus new tests for the job-listing
  endpoint and the already-downloaded no-op case.
- Explicitly NOT implemented this milestone: async ingestion (see above),
  video transformation/processing, AI filtering, publishing, scheduling,
  dashboard UI, or TikTok/Facebook work.

**Milestone 7 — Video Filter / Review**
(branch: `feature/instagram-discovery`)

- Lets a human reviewer list already-discovered/downloaded videos and mark
  each `ACCEPTED` or `REJECTED`, so a later milestone can filter on
  `status == ACCEPTED` before continuing. No AI filtering, processing,
  publishing, or dashboard UI was added — purely the review gate.
- `VideoStatus` (`app/models/enums.py`) gained two members, `ACCEPTED` and
  `REJECTED`, added between `DOWNLOADED` and `PROCESSING`. New migration
  `ce09941570ff_add_video_review_statuses.py` (`down_revision =
  716d527fc208`) does `ALTER TYPE video_status ADD VALUE` for both — native
  Postgres enums have no `DROP VALUE`, so its `downgrade()` swaps in a
  freshly built enum with the original 7 values (dropping/reapplying the
  column's `server_default` around the type swap, since a default tied to
  the old type can't be auto-cast). This downgrade fails if any row is
  currently `ACCEPTED`/`REJECTED` — acceptable for a destructive downgrade,
  verified via an explicit `alembic downgrade -1` / `upgrade head`
  round-trip against a real Postgres instance.
- A review decision is **reversible**: accept/reject both work from
  `DOWNLOADED`, `ACCEPTED`, or `REJECTED` (a reviewer can change their
  mind), and re-applying the same decision is a no-op. Any other status
  (`DISCOVERED`, `QUEUED`, `DOWNLOADING`, `PROCESSING`, `PROCESSED`,
  `FAILED`) → `409 Conflict` — you can't review a file that hasn't been
  downloaded yet.
- New `app/services/video_service.py` (mirrors `source_service.py`'s CRUD
  role for `Video`, keeping `download_service.py` focused solely on the
  download action): `list_videos`, `get_video_or_404`, `accept_video`,
  `reject_video`. Deliberately does **not** create a `ProcessingJob` —
  accept/reject is a synchronous, always-succeeds-or-409s status update,
  not a background operation with retry/failure semantics.
  `ProcessingJobType.FILTER` stays reserved for a future *automated*
  filtering milestone, which this one explicitly excludes.
- `app/repositories/video_repository.py` gained `list_videos(status,
  source_id, limit, offset)`, ordered by `discovered_at` ascending (a
  FIFO review queue) — the only paginated list endpoint in the codebase so
  far, since it's the first one meant to be worked through as a queue
  rather than fully enumerated.
- `app/api/videos.py` gained `GET /api/v1/videos` (list/filter),
  `GET /api/v1/videos/{id}` (single video), `POST /api/v1/videos/{id}/accept`,
  and `POST /api/v1/videos/{id}/reject` — all thin routes delegating to
  `video_service`, matching the existing `POST /videos/{id}/download`
  action-endpoint style (no request body) rather than a generic PATCH.
  `VideoRead` (`app/schemas/video.py`) needed no changes — it already
  exposed every field a reviewer needs.
- Tests: `tests/test_video_service.py` (new, direct service calls against
  `db_session`, same style as `test_download_service.py`) covers
  listing/filtering/pagination and every accept/reject transition
  (success, idempotent re-decision, reversal, 409 for each non-reviewable
  status, 404); `tests/test_videos_api.py` extended with full `TestClient`
  round trips for the four new endpoints.
- Explicitly NOT implemented this milestone: AI filtering, video
  transformation, publishing, scheduling, dashboard UI, TikTok/Facebook
  work, or reviewer identity/reason fields on `Video` (only
  `TimestampMixin`'s `updated_at` records when a decision changed).

**Milestone 6 — Video Download Pipeline**
(branch: `feature/instagram-discovery`)

- Given an already-discovered `Video` row (`status=DISCOVERED`), downloads
  the real video file and stores it locally, so a later milestone can
  filter/review it before republishing. Discovery (Milestone 5) is
  untouched; no TikTok/Facebook scraping was added.
- New abstract method on `SocialProvider`
  (`app/providers/social/base.py`): `get_video_download_url(source,
  external_id, source_url) -> str`. Resolved **on demand, never stored** —
  platform CDN URLs are typically short-lived/signed, so caching one on the
  `Video` row would go stale. TikTok/Facebook get a one-line
  `ProviderNotImplementedError` stub, exactly matching their other three
  methods — no real TikTok/Facebook work, just the shared abstraction.
- `app/providers/social/instagram_scraping_client.py` gained
  `get_video_download_url(permalink)`: one more plain, unauthenticated GET
  — this time at the post's own permalink page — extracting the
  `video_url` Instagram embeds in that page's `window._sharedData` for
  public video posts (`entry_data.PostPage[0].graphql.shortcode_media
  .video_url`). Same no-login/cookies/proxy/CAPTCHA-bypass posture as
  profile scraping; a non-video post (no `video_url`) is a `ProviderDataError`,
  not a guess.
- `InstagramProvider.get_video_download_url` delegates only when its
  client is `InstagramScrapingClient` (isinstance check); otherwise raises
  `ProviderNotImplementedError`. `instagram_client.py` (the retained,
  inactive Business Discovery API adapter) was **not touched** — no
  API-integration work happened in this milestone.
- `app/storage/local_storage.py` (new): pure filesystem layer, no network
  code. `build_video_path(...)` derives a deterministic
  `{storage_root}/{platform}/{source_external_id}/{video_id}{extension}`
  path; `write_stream(...)` streams bytes to a temp file, hashes (sha256)
  and sizes them while writing, then atomically renames into place — no
  partial files on crash. `Settings.storage_path` (`app/core/config.py`)
  wires up the `STORAGE_PATH` env var that `.env.example` had already
  documented but left unused.
- `app/services/download_service.py` (new) orchestrates, mirroring
  `ingestion_service.py`'s shape: loads the `Video` with its `Source`
  eagerly (`video_repository.get_by_id`), short-circuits if already
  `DOWNLOADED` (idempotent — never silently re-fetches), resolves the
  provider's download URL, streams the file itself via its own small
  `httpx` GET (a platform-agnostic CDN fetch, not provider-specific logic)
  into `local_storage`, and persists `local_path`/`checksum`/
  `file_size_bytes`/`status=DOWNLOADED` on success. Every attempt is
  tracked via a `ProcessingJob(job_type=DOWNLOAD)`
  (`app/repositories/processing_job_repository.py`, new — the first real
  consumer of that Milestone-3 model), marked running/completed/failed
  with `error_message` on the same provider-error ladder
  `ingestion_service` already uses (`ProviderNotImplementedError`→501,
  `ProviderAccountIneligibleError`→422, `ProviderConfigurationError`→500,
  `ProviderAuthenticationError`→502, `ProviderUnavailableError`→503,
  `ProviderDataError`→502). `duration_seconds` is deliberately left
  `null` — populating it needs `ffprobe`/a new dependency, out of scope,
  not fabricated.
- `POST /api/v1/videos/{video_id}/download` (new `app/api/videos.py`,
  `app/schemas/video.py::VideoRead`) runs the download synchronously in
  the request, same as `POST /sources/{id}/ingest`. No video-listing/
  filter endpoint was added — that belongs to the next ("filter/review")
  milestone. `app/workers/download_tasks.py` (new) mirrors
  `ingestion_tasks.py`: a Celery task wrapping the service, not wired to
  the endpoint, added as an extension point for a future async milestone.
- Tests: new `tests/test_storage.py` (filesystem, under `tmp_path`, never
  the real repo `storage/`), `tests/test_download_service.py` (real
  provider/repositories/DB, mocked HTTP, covering success, idempotent
  re-download skip, URL-resolution failure, and byte-fetch failure),
  `tests/test_videos_api.py` (full `TestClient` run, transports and
  `STORAGE_PATH` monkeypatched — no real network or filesystem I/O
  outside `tmp_path`); extended `test_instagram_scraping_client.py`,
  `test_instagram_provider.py`, `test_providers.py`,
  and `test_ingestion.py`'s `FakeProvider` test double for the new
  abstract method.
- Explicitly NOT implemented this milestone: TikTok/Facebook real
  scraping, `duration_seconds` extraction, a video-listing/filter API,
  dashboard UI, AI filtering, publishing, or wiring the Celery task to
  run automatically.

**Milestone 5 — Real Instagram Content Discovery (via scraping)** (previous
milestone; see git history / `app/providers/social/instagram_scraping_client.py`
docstring for full detail): Instagram discovery uses web scraping of
explicitly, manually configured public profile URLs (product decision,
superseding the milestone's original Business Discovery API approach) —
`InstagramScrapingClient` issues a single unauthenticated `GET` per page,
no login/cookies/proxy rotation/CAPTCHA solving, and fails cleanly on
blocks/rate-limits/private accounts. `InstagramProvider` defaults to it;
the Business Discovery API adapter (`instagram_client.py`,
`InstagramClient`) is retained, isolated, and independently tested as a
future drop-in option. Milestones 1–3 (commit `903f9a7`) are merged into
`develop`; Milestones 4 (`feature/content-ingestion`, latest `ff4d55e`),
5, and 6 are feature branches not yet merged into `develop`.
