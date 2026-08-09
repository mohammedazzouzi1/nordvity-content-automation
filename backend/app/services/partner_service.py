"""Business logic for partners and their sources.

Kept thin: mostly delegates to the repository layer, giving API routes a
single place to depend on instead of importing DB/model logic directly.
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.partner import Partner
from app.models.source import Source
from app.repositories import partner_repository, source_repository
from app.schemas.partner import PartnerCreate
from app.schemas.source import SourceCreate


async def create_partner(db: AsyncSession, data: PartnerCreate) -> Partner:
    return await partner_repository.create(
        db, name=data.name, description=data.description
    )


async def list_partners(db: AsyncSession) -> list[Partner]:
    return await partner_repository.list_all(db)


async def get_partner_or_404(db: AsyncSession, partner_id: uuid.UUID) -> Partner:
    partner = await partner_repository.get_by_id(db, partner_id)
    if partner is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Partner not found"
        )
    return partner


async def create_source_for_partner(
    db: AsyncSession, partner_id: uuid.UUID, data: SourceCreate
) -> Source:
    await get_partner_or_404(db, partner_id)
    return await source_repository.create(
        db,
        partner_id=partner_id,
        platform=data.platform,
        profile_url=data.profile_url,
        external_id=data.external_id,
    )
