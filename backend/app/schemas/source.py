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


class SourceUpdate(BaseModel):
    """All fields optional — only provided fields are updated.

    `platform` is intentionally not updatable: changing a source's platform
    changes which provider owns it, which is effectively a different
    source. Create a new source instead.
    """

    profile_url: str | None = None
    external_id: str | None = None
    is_active: bool | None = None
