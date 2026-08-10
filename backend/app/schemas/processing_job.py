"""Pydantic schema for ProcessingJob."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import ProcessingJobStatus, ProcessingJobType


class ProcessingJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    video_id: uuid.UUID
    job_type: ProcessingJobType
    status: ProcessingJobStatus
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
