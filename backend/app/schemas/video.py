"""Pydantic schemas for Video."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import VideoStatus
from app.schemas.ai_evaluation import AIEvaluationRead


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
    transformed_path: str | None
    transformed_checksum: str | None
    transformed_file_size_bytes: int | None
    created_at: datetime
    updated_at: datetime
    # Read from Video.latest_ai_evaluation (a Python property over the
    # already-loaded, lazy="selectin" ai_evaluations collection) -- never an
    # extra query. None if this video has never been AI filtered.
    latest_ai_evaluation: AIEvaluationRead | None
