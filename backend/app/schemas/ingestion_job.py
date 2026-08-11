"""Pydantic schema for IngestionJob."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import ProcessingJobStatus


class IngestionJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID
    status: ProcessingJobStatus
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    discovered_count: int | None
    created_count: int | None
    duplicate_count: int | None
    failed_count: int | None
    created_at: datetime
    updated_at: datetime
