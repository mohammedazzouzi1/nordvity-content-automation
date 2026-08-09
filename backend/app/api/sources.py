"""Source-scoped verification endpoints: retrieve, update, ingest.

Partner-scoped source endpoints (create/list under a partner) live in
`app.api.partners`. These routes stay thin — all business logic and
provider orchestration lives in the service layer.
"""
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.ingestion import IngestionSummary
from app.schemas.source import SourceRead, SourceUpdate
from app.services import ingestion_service, source_service

router = APIRouter(prefix="/api/v1/sources", tags=["sources"])


@router.get("/{source_id}", response_model=SourceRead)
async def get_source(source_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await source_service.get_source_or_404(db, source_id)


@router.patch("/{source_id}", response_model=SourceRead)
async def update_source(
    source_id: uuid.UUID, data: SourceUpdate, db: AsyncSession = Depends(get_db)
):
    return await source_service.update_source(db, source_id, data)


@router.post("/{source_id}/ingest", response_model=IngestionSummary)
async def ingest_source(source_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await ingestion_service.ingest_source(db, source_id)
