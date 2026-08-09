"""Pydantic schemas for Source."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import Platform


class SourceBase(BaseModel):
    platform: Platform
    profile_url: str
    external_id: str | None = None


class SourceCreate(SourceBase):
    pass


class SourceRead(SourceBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    partner_id: uuid.UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime
