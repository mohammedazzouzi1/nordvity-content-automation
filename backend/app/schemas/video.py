"""Pydantic schemas for Video."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import VideoStatus


class VideoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID
    external_id: str
    source_url: str
    caption: str | None
    status: VideoStatus
    published_at: datetime | None
    discovered_at: datetime
    local_path: str | None
    checksum: str | None
    duration_seconds: int | None
    file_size_bytes: int | None
    created_at: datetime
    updated_at: datetime
