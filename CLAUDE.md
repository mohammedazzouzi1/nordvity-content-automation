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

**Milestone 11 — AI Content Filtering**
(branch: `feature/instagram-discovery`)

- Adds the pipeline stage between download and human review: given an
  already-`DOWNLOADED` `Video`, an AI provider evaluates it and produces a
  structured decision that *feeds* the review queue rather than bypassing
  it. This directly follows the audit-and-stabilize pass done at the start
  of this milestone, which found and fixed one real regression already
  present in the uncommitted M9 tree: `backend/requirements.txt` had a
  leaked prompt string spliced directly into its first line (merged onto
  `fastapi==0.115.6` with no newline), which would have broken
  `pip install -r requirements.txt` outright. Fixed by deleting the
  leaked text; the dependency list itself was untouched. Full backend
  suite (241/241) and frontend `tsc`/`lint`/`build` were all re-verified
  clean before any new work started.
- **Key design decisions**:
  1. AI evaluation is **visual, not caption-only** — a handful of still
     frames sampled through the video (`app/media/frame_extraction.py`,
     via `ffmpeg`/`ffprobe` subprocesses, evenly spaced through the
     middle 80% of the video's duration) are sent to the AI provider
     alongside the caption. Judging "quality" or "brand suitability" from
     caption text alone would not be a genuine evaluation of the video —
     this was a deliberate rejection of the cheaper caption-only option.
     `ffmpeg`/`ffprobe` are a new **system** dependency (not a pip
     package): added to `backend/Dockerfile` via `apt-get install
     ffmpeg`, with `FFMPEG_BINARY_PATH`/`FFPROBE_BINARY_PATH` settings
     for host-based (Option B) dev where they may not be on `PATH`.
  2. **New `app/providers/ai/` abstraction**, mirroring
     `app/providers/social/`'s shape exactly: an `AIProvider` ABC
     (`evaluate(frames, caption, platform, criteria) ->
     AIEvaluationResult`) with the same typed-error taxonomy pattern
     (`AIProviderConfigurationError`/`AIProviderAuthenticationError`/
     `AIProviderUnavailableError`/`AIProviderDataError`), a registry
     (`get_ai_provider()`, keyed on `settings.ai_provider`) for future
     multi-vendor support, and one concrete implementation,
     `AnthropicAIProvider` (`anthropic` SDK, added to
     `requirements.txt`). No AI vendor was previously implied anywhere in
     the repo (`.env.example` only had a placeholder `AI_PROVIDER_API_KEY`
     that nothing read) — Anthropic was chosen as the default because
     nothing else was implied and it's what this environment already
     builds around; the abstraction itself doesn't hardcode that choice.
     Structured output is obtained via a single forced tool call
     (`submit_evaluation`), not by parsing free-form prose — the
     documented, reliable pattern for structured output from Claude.
  3. **New `ai_evaluations` table** (`AIEvaluation` model): one row per
     evaluation *run* (re-running is allowed and keeps history, most
     recent wins), storing `decision` (own `ai_decision` enum:
     `approved`/`rejected`/`review_required`/`failed`), `confidence`, four
     0–1 scores (`relevance_score`/`quality_score`/
     `brand_suitability_score`/`content_suitability_score`), `reasoning`,
     and `provider`/`model`. `Video` gained an `ai_evaluations`
     relationship (`lazy="selectin"`, newest-first) and a
     `latest_ai_evaluation` Python property reading it — surfaced on
     `VideoRead` directly (unlike jobs, which stay a separate `GET
     .../jobs` endpoint) because the review queue needs every card's AI
     decision at a glance without an N+1 fetch per video.
  4. **No new job table.** Unlike Milestone 9's `IngestionJob` (source-
     scoped, genuinely didn't fit the video-scoped `ProcessingJob` FK),
     AI filtering *is* video-scoped, so it reuses the existing
     `ProcessingJob(job_type=FILTER)` — that enum member already existed,
     unused, since the original schema. This is the "extend the existing
     job architecture, don't build a second one" rule paying off exactly
     as intended.
  5. **`VideoStatus` gained four members** — `AI_APPROVED`/`AI_REJECTED`/
     `AI_REVIEW_REQUIRED`/`AI_FAILED`, inserted between `DOWNLOADED` and
     `ACCEPTED` — via two migrations (`ac8bd8011595` for the `ALTER TYPE
     ... ADD VALUE`s, `a26522c0d105` for the `ai_evaluations` table).
     **These started as one migration and had to be split**: mixing the
     `ADD VALUE`s with the new table's `CREATE TYPE ai_decision` in a
     single transaction reproducibly made Postgres report `ai_decision`
     as already existing on the very next statement, against a verified-
     empty database — splitting them one-concern-per-migration (matching
     `ce09941570ff`'s own existing precedent) made it disappear entirely.
     Separately, `ai_evaluations`' own `decision` enum column had to be
     declared *inline* in `create_table` (letting SQLAlchemy create the
     type itself, exactly like the original `716d527fc208` schema
     migration does for every other enum) rather than via a standalone
     `sa.Enum(...).create(bind, checkfirst=True)` call first — the latter
     reproducibly hit the same "already exists" failure even alone in its
     own migration. Both migrations were round-tripped
     (`upgrade`/`downgrade -1`/`upgrade`) against a real Postgres 16
     instance before being trusted.
  6. **AI never bypasses human review.** `video_service._REVIEWABLE_STATUSES`
     was extended to accept all four new AI_* statuses (alongside the
     pre-existing `DOWNLOADED`/`ACCEPTED`/`REJECTED`) — a human can
     accept/reject a video whether or not it was ever AI filtered, and
     regardless of what the AI decided. A **confidence threshold**
     (`settings.ai_filter_confidence_threshold`, default `0.6`) is
     enforced in `ai_filter_service.execute_ai_filter`, not left to the
     model: if the model's own reported confidence falls below it, the
     decision is deterministically overridden to `REVIEW_REQUIRED`
     regardless of what the model said — a low-confidence "approved"
     never silently skips review. The brand/content criteria sent in
     every evaluation prompt are configurable via
     `settings.ai_filter_brand_criteria` (free text), not hardcoded.
- `app/services/ai_filter_service.py` follows `download_service.py`'s
  `enqueue_*`/`execute_*` split exactly, including its hardened-error
  conventions (an outer catch-all wrapping everything after the
  not-found checks, `mark_failed` itself wrapped in
  `try/except Exception: pass` so a secondary failure can't mask the
  original error). `enqueue_ai_filter` deliberately does **not** set an
  in-flight `Video.status` marker the way download's `QUEUED`/
  `DOWNLOADING` do (there was no natural "AI is currently running"
  status to add without overloading the four outcome statuses) — instead,
  duplicate-run suppression queries `ProcessingJob` directly for an
  active `FILTER` job (new `processing_job_repository.get_active_for_video`,
  mirroring `IngestionJob.get_active_for_source`'s same role). `POST
  /videos/{id}/filter` is **always 202** — same reasoning as `POST
  /sources/{id}/ingest`: there's no "already have the result" case,
  re-filtering is always a legitimate, safe thing to trigger again.
- New `GET /api/v1/videos/{id}/ai-evaluations` (most-recent-first) mirrors
  the `/jobs` endpoint's role for full evaluation history.
- **Frontend**: `Run AI Filter` button on the video detail page and on
  each still-unfiltered review-queue card; the detail page gained a
  "Latest AI Evaluation" summary (decision/confidence/scores/reasoning)
  and a full "AI Evaluation History" list; the "Download Jobs" section
  was renamed "Jobs" since it now legitimately shows FILTER jobs too
  (it already listed every `ProcessingJob` regardless of type — no
  backend change needed). The review queue now fetches all five
  reviewable statuses in parallel and merges them (no backend contract
  change) instead of only `downloaded`, and shows each card's AI decision
  badge/confidence/reasoning inline, with an "override the AI" framing in
  the page copy — the human decision stays authoritative.
- **Testing**: `test_frame_extraction.py` and the `execute_ai_filter`
  half of `test_ai_filter_service.py` run against a real, tiny,
  `ffmpeg`-synthesized (`lavfi` test pattern) video under `tmp_path` —
  skipped (not faked) if `ffmpeg`/`ffprobe` aren't resolvable, the same
  posture as this codebase's `integration` marker for a genuinely
  unavailable dependency, since CI/Docker always have it. The AI vendor
  call itself is always faked (`FakeAIProvider`/`httpx.MockTransport`
  against `AnthropicAIProvider`, exactly like every social provider
  test) — nothing in the default suite spends real API credits or
  touches the network. `test_ai_filter_tasks.py` monkeypatches
  `ai_filter_service.extract_frames`/`get_ai_provider` directly instead
  of needing `ffmpeg` at all, and — a real bug caught while writing it —
  needed the `db_session` fixture added purely for its truncate-on-
  teardown side effect, since the task test manages its own DB session
  directly (same as `test_download_tasks.py`) and without it, a
  leftover `ai_approved`-status row survived into the session-scoped
  `apply_migrations` fixture's final `downgrade to base`, which cannot
  convert a row still holding one of the four new enum values (by
  design). Full suite: **289/289** (241 baseline + 48 new).
- **End-to-end verification**: rebuilt the `backend`/`worker` Docker
  images (picking up `ffmpeg` + the `anthropic` dependency) and ran the
  real pipeline through Docker Compose end to end — a real Celery worker
  extracted real frames from a real seeded video file and correctly
  failed with a clear `AIProviderConfigurationError` (no
  `ANTHROPIC_API_KEY` configured in this environment), surfaced all the
  way to the dashboard's Jobs list, "Latest AI Evaluation" panel, and the
  review queue's AI badge — and a human could still accept the video
  straight from `AI_FAILED`, confirmed in a real browser. Note for local
  dev: running the `frontend` service's `next dev` *inside* Docker
  Desktop on Windows intermittently 404s on nested dynamic API routes
  (`/api/videos/[id]/jobs` etc.) due to what appears to be a bind-mount/
  file-watcher quirk specific to that combination — the same routes work
  correctly both in `next build` (verified) and when `next dev` runs
  natively on the host (Option B, verified). Not a code defect; noted
  here in case it recurs.
- Explicitly NOT implemented this milestone: video transformation,
  publishing, dashboard nav restructuring (AI filtering stays folded into
  the existing Videos/Review pages rather than getting its own nav
  entry — revisited in the dashboard-completion milestone), TikTok/
  Facebook AI filtering support (platform-agnostic already, no
  platform-specific work needed or done), scheduling/automatic
  triggering of AI filtering (operator-triggered per video, same as
  ingestion/download), and multi-provider AI support beyond the
  `AIProvider` abstraction itself (only Anthropic is implemented).

**Milestone 9 — Async Ingestion via Celery**
(branch: `feature/instagram-discovery`)

- Wires `POST /api/v1/sources/{id}/ingest` onto the Celery worker the same
  way Milestone 8 did for download: it now enqueues and returns
  immediately instead of blocking the request. `ingestion_tasks.py` was
  already registered on the real worker (unlike `download_tasks.py`
  before Milestone 8 — no `celery_app.py` gap to fix here).
- **Key design decision**: introduced a separate `IngestionJob` model
  (new `ingestion_jobs` table) rather than generalizing `ProcessingJob`
  with a nullable `video_id`/new `source_id`. Every existing
  `ProcessingJobType` (download/filter/transform) is inherently about one
  already-known `Video` — that's the model's whole shape, including the
  `GET /videos/{id}/jobs` endpoint Milestone 8 just built on top of it.
  Ingestion is source-scoped and *produces* videos rather than being
  about one, so it doesn't fit that FK; bolting on a nullable/polymorphic
  FK would have been the first of its kind anywhere in this schema.
  `IngestionJob.status` reuses `processing_job_status_enum` (the state
  machine is identical, and `enums.py`'s own docstring already documents
  sharing one enum type across tables) but has no `job_type` column —
  there's only one kind of source-scoped job, so a type discriminator
  would be premature. It also carries `discovered_count`/`created_count`/
  `duplicate_count`/`failed_count`, populated on completion — the actual
  result a polling client needs, which `ProcessingJob` has no equivalent
  for (download doesn't need one; the `Video` row itself is the result).
- `app/services/ingestion_service.py` split `ingest_source` into
  `enqueue_ingestion` (fast synchronous half: 404/409 checks unchanged,
  short-circuits if an `IngestionJob` is already `PENDING`/`RUNNING` for
  the source — not a correctness guard, ingestion is already safe to
  re-run via existing dedup, purely to avoid redundant scraping — then
  `celery_app.send_task("app.workers.ingest_source", ...)` by task name,
  same circular-import reasoning as `download_service`) and
  `execute_ingestion` (the discover/dedup/persist loop, unchanged, plus a
  re-check of `source.is_active` since a real time gap now exists between
  enqueue and worker pickup that didn't exist when this was synchronous).
- `POST /sources/{id}/ingest` is **always `202`** now (never `200`) —
  unlike download, there's no "already have the result, use it now" case:
  a completed `IngestionJob` is a historical record, and re-ingesting is
  always a legitimate, safe thing to do again. Returns `IngestionJobRead`
  (new schema), not `IngestionSummary` anymore — `IngestionSummary` is
  kept as `execute_ingestion`'s internal return type, feeding
  `ingestion_job_repository.mark_completed`'s four count columns.
- New `GET /api/v1/sources/{id}/ingestion-jobs` (most-recent-first) lets a
  caller see status and, once `COMPLETED`, the actual counts, or
  `error_message` if `FAILED` — reuses a new `Source.ingestion_jobs`
  `lazy="selectin"` relationship, same pattern as `Video.processing_jobs`.
  No flat `GET /api/v1/ingestion-jobs/{id}` — same reasoning Milestone 8
  used to reject the download equivalent.
- Broker-enqueue failure handling mirrors `download_service
  .enqueue_download` exactly: the job (already committed `PENDING`) gets
  marked `FAILED` with the connectivity error recorded, and the request
  gets `503`, rather than leaving a job stuck in `PENDING` forever.
- Migration `666f9ec742c0_add_ingestion_jobs_table.py` reuses the
  existing `processing_job_status` Postgres enum type (created by the
  original `716d527fc208` migration for `processing_jobs`) via
  `postgresql.ENUM(..., create_type=False)` — without that flag Alembic
  tries to `CREATE TYPE` again and fails with "type already exists";
  verified via an explicit `alembic downgrade -1` / `upgrade head`
  round-trip against a real Postgres instance, same discipline Milestone
  7's enum migration established.
- Tests never touch a real Celery worker or Redis broker, same
  established precedent: every path monkeypatches `celery_app.send_task`
  or calls a task's `.run(...)` directly. `test_ingestion.py` was
  rewritten around the `enqueue_ingestion`/`execute_ingestion` split (and
  gained the four count-column assertions); `test_ingestion_task.py`
  updated for the task's new `job_id` parameter; `test_sources_api.py`,
  `test_instagram_api.py`, and `test_instagram_ingestion.py` updated for
  the new `202`/async contract — including `test_videos_api.py`'s
  cross-milestone download-flow test, which used ingestion as setup and
  needed the same update. New `test_database.py::test_ingestion_job_
  linked_to_source` mirrors the existing per-model relationship smoke
  tests.
- **Post-implementation review fixes** (same milestone, applied before
  commit): a production-safety review found two real gaps, both closed:
  1. `execute_ingestion`/`execute_download` only caught the error types
     they already mapped (`HTTPException`/`ProviderError`) — any other
     exception (a bug, an unexpected provider/repository failure)
     propagated straight out of the Celery task, leaving the job stuck
     `RUNNING` forever with no `error_message`. Both functions now wrap
     everything after their not-found (`ValueError`) checks in one more
     outer `try/except Exception` that marks the job (and, for download,
     the video) `FAILED` with an `"Unexpected error: ..."` message before
     re-raising unchanged — an `except HTTPException: raise` ahead of it
     makes this a no-op for every already-mapped path, so no existing
     behavior changed. Proven by new tests
     (`test_execute_ingestion_unexpected_error_marks_job_failed_not_
     stuck_running`, `test_execute_download_unexpected_error_marks_job_
     and_video_failed_not_stuck_running`) that inject a plain
     `RuntimeError` a fake provider raises directly — something neither
     existing error ladder maps — and assert the job ends up `FAILED`,
     not `RUNNING`.
  2. `enqueue_ingestion`'s duplicate-run guard (`get_active_for_source`
     then `create`) was a plain check-then-act race under real
     concurrency. New migration
     `e8a53288dc4a_add_ingestion_jobs_active_unique_index.py` adds a
     Postgres **partial unique index** — `UNIQUE (source_id) WHERE status
     IN ('pending', 'running')` via `op.create_index(...,
     postgresql_where=...)`, since a plain `UniqueConstraint` can't
     express a `WHERE` clause — making the DB the actual correctness
     guarantee, not just the app-level check. `enqueue_ingestion` now
     catches the resulting `IntegrityError` from `create()`, rolls back,
     and re-queries `get_active_for_source` to return the concurrent
     winner instead of a raw 500 — no new API contract. **Found and fixed
     a real bug while wiring this up**: the rollback expires every ORM
     object in the session (independent of `expire_on_commit`), so the
     handler must not touch `source.id` afterward — it uses the
     function's own `source_id` parameter (never tied to ORM state)
     instead. True concurrent-transaction testing isn't reliable in this
     codebase's single-connection-per-test architecture, so this is
     verified deterministically instead: `test_database.py` proves the
     index itself (two `PENDING`/`RUNNING` rows for one source →
     `IntegrityError`; two `COMPLETED` rows → no error, proving it's
     genuinely partial) and `test_ingestion.py` proves the handler by
     monkeypatching `create()` to insert-then-raise, simulating losing
     the race deterministically.
- **Follow-up production-safety review** (same milestone, before commit):
  a second pass specifically re-investigated the dedup-loop finding
  flagged by the first review as "deliberately out of scope" — it turned
  out to be a real, deterministically-reproducible bug in the code being
  committed, not a hypothetical, so it was fixed rather than left:
  1. `execute_ingestion`'s dedup loop had the identical "`db.rollback()`
     then touch a possibly-expired `source.id`" shape as the
     `enqueue_ingestion` bug above — `except IntegrityError: await
     db.rollback(); duplicates += 1`, followed by *both* the loop's next
     iteration *and* the post-loop `IngestionSummary` construction
     reading `source.id` again. Reproduced on demand by monkeypatching
     `video_repository.create` so its first call raises `IntegrityError`
     (simulating a concurrently-created duplicate video) and its second
     call succeeds for real — confirmed to crash with `MissingGreenlet`
     against the unfixed code, then confirmed fixed by switching every
     at-risk read in and after the loop to the `source_id` parameter
     (same fix shape as `enqueue_ingestion`'s). New test
     `test_execute_ingestion_integrity_error_mid_loop_does_not_break_
     later_iterations` proves it, verified against both the broken and
     fixed code.
  2. Verified what happens if the catch-all's own `mark_failed()` call
     itself raises (e.g. the DB connection is the actual problem): a bare
     `except Exception as exc: await mark_failed(...); raise` would let
     the *secondary* exception silently replace the *original* one in
     what propagates (confirmed empirically — reverting the fix makes the
     wrong exception surface). All three `mark_failed`/`mark_completed`
     call sites added or touched in this milestone's own diff (both
     `execute_*` catch-alls, plus `enqueue_ingestion`'s pre-existing
     broker-failure handler, which shares the file) now wrap the
     `mark_failed` call in its own `try/except Exception: pass` so a
     secondary failure can't mask the original error or (for
     `enqueue_ingestion`) prevent the intended clean `503` from still
     being raised. `enqueue_download`'s equivalent (Milestone 8, already
     committed) was left untouched — out of scope, not part of this
     diff. Proven by two new tests asserting the *original* exception
     (not `mark_failed`'s) is what a caller actually sees.
  - Full backend suite: **241/241 passing** after both rounds of fixes,
    migration `upgrade`/`downgrade -1`/`upgrade` round-tripped again.
- Explicitly NOT implemented this milestone: generalizing `ProcessingJob`
  (considered and rejected), a watchdog/timeout for jobs stuck `RUNNING`
  after a worker crash (not solved for download either), scheduling/
  periodic automatic ingestion, any change to discovery logic itself,
  TikTok/Facebook real integration, video transformation, publishing, or
  the dashboard UI.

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
