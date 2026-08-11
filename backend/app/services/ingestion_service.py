"""Orchestrates discovering and persisting videos for a Source.

Split into two halves, mirroring download_service.py's shape:
- `enqueue_ingestion`: the fast, synchronous half a request handles
  directly -- validates the source, short-circuits if a run is already in
  flight, creates an IngestionJob(PENDING), and hands the job off to the
  Celery worker via `celery_app.send_task` (by task name, not a direct
  import of `ingestion_tasks` -- that module imports this one to run the
  work, so importing it back here would be circular).
- `execute_ingestion`: the actual discover/dedup/persist work, run by the
  worker (`app.workers.ingestion_tasks.ingest_source_task`) -- re-loads the
  source and job fresh by id, since this runs in a separate process.

Kept entirely out of the API layer so routes stay thin:
request -> service -> provider -> repository -> response.
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.ingestion_job import IngestionJob
from app.providers.social.base import (
    DiscoveredVideo,
    ProviderAccountIneligibleError,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderDataError,
    ProviderError,
    ProviderNotImplementedError,
    ProviderUnavailableError,
    SocialProvider,
)
from app.providers.social.registry import get_provider
from app.repositories import ingestion_job_repository, source_repository, video_repository
from app.schemas.ingestion import IngestionSummary
from app.services.job_staleness import is_stale
from app.workers.celery_app import celery_app


async def enqueue_ingestion(db: AsyncSession, source_id: uuid.UUID) -> IngestionJob:
    source = await source_repository.get_by_id(db, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    if not source.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Source is not active"
        )

    active_job = await ingestion_job_repository.get_active_for_source(db, source.id)
    if active_job is not None:
        threshold = get_settings().stale_job_threshold_seconds
        if is_stale(active_job, threshold_seconds=threshold):
            # The worker that picked this job up most likely crashed --
            # reclaim it (FAILED, with a clear reason) instead of letting
            # it block every future ingestion attempt for this source
            # forever. Falls through to enqueue a fresh job below.
            await ingestion_job_repository.mark_failed(
                db,
                active_job,
                f"Job timed out after {threshold}s with no progress "
                "(worker likely crashed) -- marked failed to allow retry.",
            )
        else:
            # Already queued or running -- don't enqueue a duplicate,
            # wasteful scraping run. Ingestion is safe to re-run (dedup
            # handles correctness), this guard is purely about not doing
            # redundant work.
            return active_job

    try:
        job = await ingestion_job_repository.create(db, source_id=source.id)
    except IntegrityError:
        # Lost the race: the partial unique index on ingestion_jobs
        # (source_id WHERE status IN pending/running) caught a concurrent
        # request that created the active job first, in the gap between
        # our check above and this insert. The DB is the final word here
        # -- same pattern already used for concurrent duplicate videos in
        # execute_ingestion's persist loop.
        await db.rollback()
        # `db.rollback()` expires every object in the session, so `source`
        # can no longer be safely attribute-accessed here (that would
        # trigger a synchronous lazy-reload outside an async context) --
        # use the function's own `source_id` parameter instead, which
        # never depended on the ORM object's state.
        concurrent_job = await ingestion_job_repository.get_active_for_source(db, source_id)
        if concurrent_job is not None:
            return concurrent_job
        # The constraint fired but no active job is visible on re-query --
        # genuinely unexpected (the conflicting job would have had to
        # finish in the instant between our rollback and this re-query).
        # Don't invent a response for it; let it surface honestly.
        raise

    try:
        celery_app.send_task(
            "app.workers.ingest_source",
            kwargs={"source_id": str(source.id), "job_id": str(job.id)},
        )
    except Exception as exc:
        # The job is already committed as PENDING -- leave an inspectable
        # trail instead of a job stuck in PENDING forever.
        try:
            await ingestion_job_repository.mark_failed(
                db, job, f"Could not enqueue ingestion job: {exc}"
            )
        except Exception:
            # Best-effort: if we can't even persist the failure, don't let
            # that secondary failure replace the intended, clean 503 below.
            pass
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not enqueue the ingestion job.",
        ) from exc

    return job


async def execute_ingestion(
    db: AsyncSession,
    source_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    provider: SocialProvider | None = None,
) -> IngestionSummary:
    source = await source_repository.get_by_id(db, source_id)
    if source is None:
        raise ValueError(f"Source {source_id} not found")
    job = await ingestion_job_repository.get_by_id(db, job_id)
    if job is None:
        raise ValueError(f"IngestionJob {job_id} not found")

    # From here on, `job` is guaranteed to exist, so any unexpected
    # exception -- not just the ones already mapped below -- can and must
    # mark it FAILED rather than leaving it stuck RUNNING forever with no
    # error_message and no visibility outside worker logs.
    try:
        await ingestion_job_repository.mark_running(db, job)

        if not source.is_active:
            # The source could have been deactivated in the gap between
            # enqueueing and the worker picking this job up -- re-check
            # rather than trusting the state from enqueue time.
            await ingestion_job_repository.mark_failed(db, job, "Source is not active")
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source is not active")

        active_provider = provider or get_provider(source.platform)

        try:
            discovered_videos = await _discover(active_provider, source)
        except HTTPException as exc:
            await ingestion_job_repository.mark_failed(db, job, exc.detail)
            raise

        created = 0
        duplicates = 0
        failed = 0

        for discovered in discovered_videos:
            if not _is_valid(discovered):
                failed += 1
                continue

            # Uses the `source_id` parameter, not `source.id`: a prior
            # iteration's `db.rollback()` below expires every object in the
            # session, and `source` is read on every iteration -- once
            # expired, `source.id` would trigger a synchronous lazy-reload
            # outside an async context (MissingGreenlet). `source_id` never
            # depends on the ORM object's state, so it's always safe here.
            existing = await video_repository.get_by_source_and_external_id(
                db, source_id, discovered.external_id
            )
            if existing is not None:
                duplicates += 1
                continue

            try:
                await video_repository.create(
                    db,
                    source_id=source_id,
                    external_id=discovered.external_id,
                    source_url=discovered.source_url,
                    caption=discovered.caption,
                    published_at=discovered.published_at,
                )
                created += 1
            except IntegrityError:
                # Same video discovered concurrently by another request; the
                # database's unique constraint is the final word here.
                await db.rollback()
                duplicates += 1

        summary = IngestionSummary(
            source_id=source_id,
            discovered=len(discovered_videos),
            created=created,
            duplicates=duplicates,
            failed=failed,
        )
        await ingestion_job_repository.mark_completed(
            db,
            job,
            discovered_count=summary.discovered,
            created_count=summary.created,
            duplicate_count=summary.duplicates,
            failed_count=summary.failed,
        )
        return summary
    except HTTPException:
        # Already mapped and the job already marked FAILED by the inner
        # handler above -- nothing more to do here.
        raise
    except Exception as exc:
        try:
            await ingestion_job_repository.mark_failed(db, job, f"Unexpected error: {exc}")
        except Exception:
            # Best-effort: if we can't even persist the failure (e.g. the
            # DB connection itself is the problem), don't let that second
            # failure replace/hide the original `exc` in what propagates.
            pass
        raise


async def _discover(provider: SocialProvider, source) -> list[DiscoveredVideo]:
    try:
        return await provider.discover_videos(source)
    except ProviderNotImplementedError as exc:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)
        ) from exc
    except ProviderAccountIneligibleError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except ProviderConfigurationError as exc:
        # Our own credentials/config are missing — a deployment problem,
        # not something the caller can fix by retrying or changing input.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    except ProviderAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ProviderDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    except ProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc


def _is_valid(discovered: DiscoveredVideo) -> bool:
    return bool(discovered.external_id) and bool(discovered.source_url)
