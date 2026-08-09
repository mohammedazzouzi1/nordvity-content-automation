"""Minimal Partner/Source verification endpoints.

These exist to prove the database foundation end-to-end (create/retrieve a
Partner, link a Source to it). This is not the full dashboard API — that is
scoped to future milestones.
"""
import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.partner import PartnerCreate, PartnerRead
from app.schemas.source import SourceCreate, SourceRead
from app.services import partner_service, source_service

router = APIRouter(prefix="/api/v1/partners", tags=["partners"])


@router.post("", response_model=PartnerRead, status_code=status.HTTP_201_CREATED)
async def create_partner(data: PartnerCreate, db: AsyncSession = Depends(get_db)):
    return await partner_service.create_partner(db, data)


@router.get("", response_model=list[PartnerRead])
async def list_partners(db: AsyncSession = Depends(get_db)):
    return await partner_service.list_partners(db)


@router.get("/{partner_id}", response_model=PartnerRead)
async def get_partner(partner_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await partner_service.get_partner_or_404(db, partner_id)


@router.post(
    "/{partner_id}/sources",
    response_model=SourceRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_source(
    partner_id: uuid.UUID, data: SourceCreate, db: AsyncSession = Depends(get_db)
):
    return await source_service.create_source_for_partner(db, partner_id, data)


@router.get("/{partner_id}/sources", response_model=list[SourceRead])
async def list_partner_sources(
    partner_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    return await source_service.list_sources_for_partner(db, partner_id)
