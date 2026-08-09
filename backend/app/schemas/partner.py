"""Pydantic schemas for Partner."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.source import SourceRead


class PartnerBase(BaseModel):
    name: str
    description: str | None = None


class PartnerCreate(PartnerBase):
    pass


class PartnerRead(PartnerBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime
    sources: list[SourceRead] = []
