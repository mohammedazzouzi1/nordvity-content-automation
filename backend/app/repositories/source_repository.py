"""Data-access functions for Source."""
import uuid

from sqlalchemy import select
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


async def get_by_id(db: AsyncSession, source_id: uuid.UUID) -> Source | None:
    return await db.get(Source, source_id)


async def list_by_partner(db: AsyncSession, partner_id: uuid.UUID) -> list[Source]:
    result = await db.execute(
        select(Source).where(Source.partner_id == partner_id).order_by(Source.created_at)
    )
    return list(result.scalars().all())


async def update(
    db: AsyncSession,
    source: Source,
    *,
    profile_url: str,
    external_id: str | None,
    is_active: bool,
) -> Source:
    source.profile_url = profile_url
    source.external_id = external_id
    source.is_active = is_active
    await db.commit()
    await db.refresh(source)
    return source
