"""Data-access functions for Source."""
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import Platform
from app.models.source import Source


async def create(
    db: AsyncSession,
    *,
    partner_id: uuid.UUID,
    platform: Platform,
    profile_url: str,
    external_id: str | None,
) -> Source:
    source = Source(
        partner_id=partner_id,
        platform=platform,
        profile_url=profile_url,
        external_id=external_id,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return source
