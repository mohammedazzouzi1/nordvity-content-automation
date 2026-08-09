"""Data-access functions for Video."""
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
