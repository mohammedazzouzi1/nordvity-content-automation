"""Orchestrates downloading an already-discovered Video's file to local storage.

Flow: load Video (with its Source) -> short-circuit if already downloaded
-> resolve provider -> resolve a direct download URL -> stream the file to
local storage while hashing/sizing it -> persist local_path/checksum/
file_size_bytes and status=DOWNLOADED, tracked via a ProcessingJob(DOWNLOAD).

Mirrors ingestion_service.py's shape: thin, HTTPException at the API
boundary, optional provider injection (plus, here, storage_root/http_client)
for tests — the same pattern ingestion_service uses for `provider`.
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
from app.storage import local_storage

DEFAULT_EXTENSION = ".mp4"
_CONTENT_TYPE_EXTENSIONS = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}
DOWNLOAD_TIMEOUT_SECONDS = 30.0


async def download_video(
    db: AsyncSession,
    video_id: uuid.UUID,
    *,
    provider: SocialProvider | None = None,
    storage_root: str | Path | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> Video:
    video = await video_repository.get_by_id(db, video_id)
    if video is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    # Captured once, up front, while eagerly loaded — never re-read from
    # `video.source` after a later db.refresh(video) below.
    source = video.source

    if video.status == VideoStatus.DOWNLOADED and video.local_path:
        # Idempotent: never silently re-fetch a video we already have.
        return video

    active_provider = provider or get_provider(source.platform)
    root = storage_root if storage_root is not None else get_settings().storage_path

    job = await processing_job_repository.create(
        db, video_id=video.id, job_type=ProcessingJobType.DOWNLOAD
    )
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
