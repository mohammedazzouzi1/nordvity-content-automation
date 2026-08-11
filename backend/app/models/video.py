"""Video: a discovered source video/reel.

We only store metadata about discovered videos in this milestone — no
downloading, filtering, or processing happens here.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import VideoStatus, video_status_enum

if TYPE_CHECKING:
    from app.models.ai_evaluation import AIEvaluation
    from app.models.processing_job import ProcessingJob
    from app.models.publication import Publication
    from app.models.source import Source


class Video(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "videos"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "external_id", name="uq_videos_source_id_external_id"
        ),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[VideoStatus] = mapped_column(
        video_status_enum,
        nullable=False,
        default=VideoStatus.DISCOVERED,
        server_default=VideoStatus.DISCOVERED.value,
        index=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    local_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(128), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # The transformed (normalized format/codec/resolution), publication-
    # ready output -- see app/services/transform_service.py. Mirrors the
    # local_path/checksum/file_size_bytes trio above exactly; both sets
    # coexist on the same row since the original download is never
    # overwritten, only ever read from.
    transformed_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    transformed_checksum: Mapped[str | None] = mapped_column(String(128), nullable=True)
    transformed_file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    source: Mapped["Source"] = relationship(back_populates="videos")
    processing_jobs: Mapped[list["ProcessingJob"]] = relationship(
        back_populates="video", lazy="selectin"
    )
    publications: Mapped[list["Publication"]] = relationship(
        back_populates="video", lazy="selectin"
    )
    ai_evaluations: Mapped[list["AIEvaluation"]] = relationship(
        back_populates="video",
        lazy="selectin",
        order_by="desc(AIEvaluation.created_at)",
    )

    @property
    def latest_ai_evaluation(self) -> "AIEvaluation | None":
        """Most recent evaluation, or None if this video has never been AI
        filtered. `ai_evaluations` is already ordered newest-first, so this
        is a cheap read of an already-loaded (lazy="selectin") collection --
        no extra query."""
        return self.ai_evaluations[0] if self.ai_evaluations else None
