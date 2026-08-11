"""Business logic for reviewing Videos: listing and accept/reject decisions.

Mirrors source_service.py's role for Source (CRUD/lookup helpers), kept
separate from download_service.py so that module stays focused solely on
the download action.
"""
import uuid
from pathlib import Path

from fastapi import HTTPException, status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.enums import VideoStatus
from app.models.video import Video
from app.repositories import video_repository

# A video can only be reviewed once it's actually been downloaded, and a
# decision is reversible (a reviewer can change their mind), so accept/reject
# both accept videos already in either decided state too. The four AI_*
# statuses are also reviewable: AI filtering (see ai_filter_service.py) is
# an optional step that feeds this stage but never bypasses it -- a human
# can accept/reject a video whether or not it was ever AI filtered, and
# regardless of what the AI decided (the human decision is authoritative).
_REVIEWABLE_STATUSES = {
    VideoStatus.DOWNLOADED,
    VideoStatus.AI_APPROVED,
    VideoStatus.AI_REJECTED,
    VideoStatus.AI_REVIEW_REQUIRED,
    VideoStatus.AI_FAILED,
    VideoStatus.ACCEPTED,
    VideoStatus.REJECTED,
}


async def list_videos(
    db: AsyncSession,
    *,
    status: VideoStatus | None = None,
    source_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Video]:
    return await video_repository.list_videos(
        db, status=status, source_id=source_id, limit=limit, offset=offset
    )


async def get_video_or_404(db: AsyncSession, video_id: uuid.UUID) -> Video:
    video = await video_repository.get_by_id(db, video_id)
    if video is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Video not found")
    return video


async def get_video_file_path_or_404(db: AsyncSession, video_id: uuid.UUID) -> Path:
    """Resolves the local (original download) file path for an
    already-downloaded Video, for streaming to the dashboard's <video>
    preview player."""
    video = await get_video_or_404(db, video_id)
    if not video.local_path:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Video has no downloaded file yet.",
        )
    return _resolve_and_verify_path(video.local_path)


async def get_video_transformed_file_path_or_404(db: AsyncSession, video_id: uuid.UUID) -> Path:
    """Resolves the transformed (publication-ready) output's file path,
    for previewing the actual transform result -- distinct from the
    original download above, which stays available even after a
    transform runs."""
    video = await get_video_or_404(db, video_id)
    if not video.transformed_path:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Video has no transformed file yet.",
        )
    return _resolve_and_verify_path(video.transformed_path)


def _resolve_and_verify_path(raw_path: str) -> Path:
    """`raw_path` is always written by download_service/transform_service
    from a server-computed, non-user-controlled path (never taken directly
    from request input) -- but it's still verified to resolve inside
    settings.storage_path before being handed to FileResponse, as a
    defense-in-depth guard against ever serving an arbitrary filesystem
    path if that invariant is ever violated by a future change."""
    storage_root = Path(get_settings().storage_path).resolve()
    file_path = Path(raw_path).resolve()
    if storage_root not in file_path.parents:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Video file not found."
        )
    if not file_path.is_file():
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Video file not found."
        )
    return file_path


async def accept_video(db: AsyncSession, video_id: uuid.UUID) -> Video:
    return await _set_review_status(db, video_id, VideoStatus.ACCEPTED)


async def reject_video(db: AsyncSession, video_id: uuid.UUID) -> Video:
    return await _set_review_status(db, video_id, VideoStatus.REJECTED)


async def _set_review_status(
    db: AsyncSession, video_id: uuid.UUID, target_status: VideoStatus
) -> Video:
    video = await get_video_or_404(db, video_id)
    if video.status not in _REVIEWABLE_STATUSES:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Video cannot be reviewed while in status '{video.status.value}'; "
                "it must be downloaded first."
            ),
        )
    if video.status == target_status:
        return video
    return await video_repository.update_status(db, video, target_status)
