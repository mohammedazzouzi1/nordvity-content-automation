"""Data-access functions for Video."""
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import VideoStatus
from app.models.video import Video


async def get_by_source_and_external_id(
    db: AsyncSession, source_id: uuid.UUID, external_id: str
) -> Video | None:
    result = await db.execute(
        select(Video).where(
            Video.source_id == source_id, Video.external_id == external_id
        )
    )
    return result.scalar_one_or_none()


async def get_by_id(db: AsyncSession, video_id: uuid.UUID) -> Video | None:
    """Loads a Video with its Source eagerly (needed to resolve the right
    provider/platform for downloading), instead of Video.source's default
    lazy load, which would fail outside an async-aware context."""
    result = await db.execute(
        select(Video).options(selectinload(Video.source)).where(Video.id == video_id)
    )
    return result.scalar_one_or_none()


async def create(
    db: AsyncSession,
    *,
    source_id: uuid.UUID,
    external_id: str,
    source_url: str,
    caption: str | None = None,
    published_at: datetime | None = None,
) -> Video:
    video = Video(
        source_id=source_id,
        external_id=external_id,
        source_url=source_url,
        caption=caption,
        published_at=published_at,
    )
    db.add(video)
    await db.commit()
    await db.refresh(video)
    return video


async def update_status(db: AsyncSession, video: Video, status: VideoStatus) -> Video:
    video.status = status
    await db.commit()
    await db.refresh(video)
    return video


async def update_download_result(
    db: AsyncSession,
    video: Video,
    *,
    local_path: str,
    checksum: str,
    file_size_bytes: int,
) -> Video:
    video.local_path = local_path
    video.checksum = checksum
    video.file_size_bytes = file_size_bytes
    video.status = VideoStatus.DOWNLOADED
    await db.commit()
    await db.refresh(video)
    return video
