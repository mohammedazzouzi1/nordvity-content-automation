"""Pydantic schemas for AIEvaluation."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import AIDecision


class AIEvaluationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    video_id: uuid.UUID
    decision: AIDecision
    confidence: float | None
    relevance_score: float | None
    quality_score: float | None
    brand_suitability_score: float | None
    content_suitability_score: float | None
    reasoning: str | None
    provider: str
    model: str
    created_at: datetime
    updated_at: datetime
