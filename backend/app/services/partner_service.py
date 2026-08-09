"""Business logic for partners.

Kept thin: mostly delegates to the repository layer, giving API routes a
single place to depend on instead of importing DB/model logic directly.
Source business logic (including creating a source for a partner) lives in
`app.services.source_service`.
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.partner import Partner
from app.repositories import partner_repository
from app.schemas.partner import PartnerCreate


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
