"""Orchestrates downloading an already-discovered Video's file to local storage.

Split into two halves:
- `enqueue_download`: the fast, synchronous half a request handles directly
  -- validates the video, creates a ProcessingJob(DOWNLOAD, PENDING), sets
  the video to QUEUED, and hands the job off to the Celery worker via
  `celery_app.send_task` (by task name, not a direct import of
  `download_tasks` -- that module imports this one to run the work, so
  importing it back here would be circular).
- `execute_download`: the actual fetch/store work, run by the worker
  (`app.workers.download_tasks.download_video_task`) -- re-loads the video
  and job fresh by id, since this runs in a separate process. Mirrors
  ingestion_service.py's shape: thin, HTTPException on provider errors,
  optional provider/storage_root/http_client injection for tests.
"""
import uuid
from pathlib import Path

import httpx
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.enums import ProcessingJobType, VideoStatus
from app.models.video import Video
from app.providers.social.base import (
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
from app.repositories import processing_job_repository, video_repository
from app.services.job_staleness import is_stale
from app.storage import local_storage
from app.workers.celery_app import celery_app

DEFAULT_EXTENSION = ".mp4"
_CONTENT_TYPE_EXTENSIONS = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}
DOWNLOAD_TIMEOUT_SECONDS = 30.0

# A video already has a file on disk in all three of these -- re-enqueueing
# would silently overwrite an already-downloaded (and possibly already
# reviewed) file.
_ALREADY_HAS_FILE_STATUSES = {VideoStatus.DOWNLOADED, VideoStatus.ACCEPTED, VideoStatus.REJECTED}
# A download is already in flight -- don't double-enqueue.
_IN_FLIGHT_STATUSES = {VideoStatus.QUEUED, VideoStatus.DOWNLOADING}


async def enqueue_download(db: AsyncSession, video_id: uuid.UUID) -> Video:
    video = await video_repository.get_by_id(db, video_id)
    if video is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    if video.status in _ALREADY_HAS_FILE_STATUSES and video.local_path:
        # Idempotent: never silently re-fetch/overwrite a file we already have.
        return video
    if video.status in _IN_FLIGHT_STATUSES:
        # Genuinely in flight in the overwhelming majority of cases -- but
        # confirm against the actual DOWNLOAD job rather than trusting the
        # video status blindly, since a crashed worker leaves the video
        # stuck QUEUED/DOWNLOADING forever with no job ever reaching a
        # terminal state. If no job is found (e.g. some historical/test
        # data with a bare status and no job row), preserve the original,
        # unconditional short-circuit exactly.
        active_job = await processing_job_repository.get_active_for_video(
            db, video.id, job_type=ProcessingJobType.DOWNLOAD
        )
        threshold = get_settings().stale_job_threshold_seconds
        if active_job is None or not is_stale(active_job, threshold_seconds=threshold):
            return video
        # The worker that picked this job up most likely crashed --
        # reclaim both the job and the video (FAILED) instead of leaving
        # this video permanently stuck, unable to ever be re-queued.
        # Falls through to enqueue a fresh job below.
        await processing_job_repository.mark_failed(
            db,
            active_job,
            f"Job timed out after {threshold}s with no progress "
            "(worker likely crashed) -- marked failed to allow retry.",
        )
        video = await video_repository.update_status(db, video, VideoStatus.FAILED)

    job = await processing_job_repository.create(
        db, video_id=video.id, job_type=ProcessingJobType.DOWNLOAD
    )
    video = await video_repository.update_status(db, video, VideoStatus.QUEUED)

    try:
        celery_app.send_task(
            "app.workers.download_video",
            kwargs={"video_id": str(video.id), "job_id": str(job.id)},
        )
    except Exception as exc:
        # The job/video are already committed as QUEUED -- leave an
        # inspectable trail instead of a job stuck in PENDING forever.
        await video_repository.update_status(db, video, VideoStatus.FAILED)
        await processing_job_repository.mark_failed(db, job, f"Could not enqueue download job: {exc}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not enqueue the download job.",
        ) from exc

    return video


async def execute_download(
    db: AsyncSession,
    video_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    provider: SocialProvider | None = None,
    storage_root: str | Path | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> Video:
    video = await video_repository.get_by_id(db, video_id)
    if video is None:
        raise ValueError(f"Video {video_id} not found")
    job = await processing_job_repository.get_by_id(db, job_id)
    if job is None:
        raise ValueError(f"ProcessingJob {job_id} not found")

    # Captured once, up front, while eagerly loaded -- never re-read from
    # `video.source` after a later db.refresh(video) below.
    source = video.source

    # From here on, `video` and `job` are both guaranteed to exist, so any
    # unexpected exception -- not just the ones already mapped below --
    # can and must mark them FAILED rather than leaving the job stuck
    # RUNNING forever with no error_message and no visibility outside
    # worker logs.
    try:
        active_provider = provider or get_provider(source.platform)
        root = storage_root if storage_root is not None else get_settings().storage_path

        await processing_job_repository.mark_running(db, job)
        video = await video_repository.update_status(db, video, VideoStatus.DOWNLOADING)

        try:
            download_url = await active_provider.get_video_download_url(
                source, video.external_id, video.source_url
            )
            dest_path, checksum, size = await _fetch_and_store(
                download_url,
                video_id=video.id,
                source=source,
                storage_root=root,
                http_client=http_client,
            )
        except ProviderError as exc:
            await video_repository.update_status(db, video, VideoStatus.FAILED)
            await processing_job_repository.mark_failed(db, job, str(exc))
            raise _map_provider_error(exc) from exc

        video = await video_repository.update_download_result(
            db, video, local_path=str(dest_path), checksum=checksum, file_size_bytes=size
        )
        await processing_job_repository.mark_completed(db, job)
        return video
    except HTTPException:
        # Already mapped and the video/job already marked FAILED by the
        # inner handler above -- nothing more to do here.
        raise
    except Exception as exc:
        try:
            await video_repository.update_status(db, video, VideoStatus.FAILED)
            await processing_job_repository.mark_failed(db, job, f"Unexpected error: {exc}")
        except Exception:
            # Best-effort: if we can't even persist the failure (e.g. the
            # DB connection itself is the problem), don't let that second
            # failure replace/hide the original `exc` in what propagates.
            pass
        raise


async def _fetch_and_store(
    download_url: str,
    *,
    video_id: uuid.UUID,
    source,
    storage_root: str | Path,
    http_client: httpx.AsyncClient | None,
) -> tuple[Path, str, int]:
    client = http_client or httpx.AsyncClient(
        timeout=DOWNLOAD_TIMEOUT_SECONDS, follow_redirects=True
    )
    try:
        async with client.stream("GET", download_url) as response:
            _check_download_response(response)
            dest_path = local_storage.build_video_path(
                storage_root=storage_root,
                platform=source.platform,
                source_external_id=source.external_id or str(source.id),
                video_id=video_id,
                extension=_extension_for(response.headers.get("content-type")),
            )
            checksum, size = await local_storage.write_stream(
                dest_path, response.aiter_bytes()
            )
    except httpx.TimeoutException as exc:
        raise ProviderUnavailableError("Timed out downloading the video file.") from exc
    except httpx.HTTPError as exc:
        raise ProviderUnavailableError(
            f"Could not download the video file: {exc.__class__.__name__}."
        ) from exc

    return dest_path, checksum, size


def _check_download_response(response: httpx.Response) -> None:
    if response.status_code == 429:
        raise ProviderUnavailableError("Video file download was rate-limited.")
    if response.status_code >= 500:
        raise ProviderUnavailableError(
            f"Video file host returned a server error (HTTP {response.status_code})."
        )
    if response.status_code >= 400:
        raise ProviderDataError(
            f"Video file download failed (HTTP {response.status_code})."
        )


def _extension_for(content_type: str | None) -> str:
    if not content_type:
        return DEFAULT_EXTENSION
    mime = content_type.split(";")[0].strip().lower()
    return _CONTENT_TYPE_EXTENSIONS.get(mime, DEFAULT_EXTENSION)


def _map_provider_error(exc: ProviderError) -> HTTPException:
    # Mirrors ingestion_service._discover's error ladder exactly, kept
    # local/duplicated rather than shared so this module doesn't need to
    # touch ingestion_service.py.
    if isinstance(exc, ProviderNotImplementedError):
        return HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc))
    if isinstance(exc, ProviderAccountIneligibleError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    if isinstance(exc, ProviderConfigurationError):
        return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    if isinstance(exc, ProviderAuthenticationError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, ProviderUnavailableError):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
