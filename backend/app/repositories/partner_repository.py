"""Data-access functions for Partner."""
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.partner import Partner


async def create(db: AsyncSession, *, name: str, description: str | None) -> Partner:
    partner = Partner(name=name, description=description)
    db.add(partner)
    await db.commit()
    await db.refresh(partner)
    return partner


async def get_by_id(db: AsyncSession, partner_id: uuid.UUID) -> Partner | None:
    return await db.get(Partner, partner_id)


async def list_all(db: AsyncSession) -> list[Partner]:
    result = await db.execute(select(Partner).order_by(Partner.created_at))
    return list(result.scalars().all())
