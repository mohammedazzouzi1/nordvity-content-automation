"""AIEvaluation: the recorded result of one AI content-filtering run for a Video.

A Video can accumulate multiple evaluations over time (re-runs are allowed,
e.g. after a criteria/model change) -- the most recent one is what the
review queue and dashboard show. This table exists separately from
ProcessingJob because ProcessingJob(job_type=FILTER) already tracks *that a
run happened* (status/timestamps/error_message, same as DOWNLOAD); this
table stores the actual *result* a run produced, which ProcessingJob has no
columns for, mirroring how IngestionJob's count columns exist alongside
(not instead of) its own status tracking.
"""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import AIDecision, ai_decision_enum

if TYPE_CHECKING:
    from app.models.video import Video


class AIEvaluation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ai_evaluations"

    video_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("videos.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    decision: Mapped[AIDecision] = mapped_column(ai_decision_enum, nullable=False, index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    brand_suitability_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    content_suitability_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)

    video: Mapped["Video"] = relationship(back_populates="ai_evaluations")
