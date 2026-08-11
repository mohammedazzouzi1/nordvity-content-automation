"""Data-access functions for AIEvaluation."""
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_evaluation import AIEvaluation
from app.models.enums import AIDecision


async def create(
    db: AsyncSession,
    *,
    video_id: uuid.UUID,
    decision: AIDecision,
    confidence: float | None,
    relevance_score: float | None,
    quality_score: float | None,
    brand_suitability_score: float | None,
    content_suitability_score: float | None,
    reasoning: str | None,
    provider: str,
    model: str,
) -> AIEvaluation:
    evaluation = AIEvaluation(
        video_id=video_id,
        decision=decision,
        confidence=confidence,
        relevance_score=relevance_score,
        quality_score=quality_score,
        brand_suitability_score=brand_suitability_score,
        content_suitability_score=content_suitability_score,
        reasoning=reasoning,
        provider=provider,
        model=model,
    )
    db.add(evaluation)
    await db.commit()
    await db.refresh(evaluation)
    return evaluation
