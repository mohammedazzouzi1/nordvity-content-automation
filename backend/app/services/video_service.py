"""Business logic for reviewing Videos: listing and accept/reject decisions.

Mirrors source_service.py's role for Source (CRUD/lookup helpers), kept
separate from download_service.py so that module stays focused solely on
the download action.
"""
import uuid

from fastapi import HTTPException, status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import VideoStatus
from app.models.video import Video
from app.repositories import video_repository

# A video can only be reviewed once it's actually been downloaded, and a
# decision is reversible (a reviewer can change their mind), so accept/reject
# both accept videos already in either decided state too.
_REVIEWABLE_STATUSES = {VideoStatus.DOWNLOADED, VideoStatus.ACCEPTED, VideoStatus.REJECTED}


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
