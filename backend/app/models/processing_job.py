"""ProcessingJob: a background processing operation associated with a Video.

Generic placeholder for future Celery-backed operations (download, filter,
transform) — no job execution logic lives here yet.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import (
    ProcessingJobStatus,
    ProcessingJobType,
    processing_job_status_enum,
    processing_job_type_enum,
)

if TYPE_CHECKING:
    from app.models.video import Video


class ProcessingJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "processing_jobs"

    video_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("videos.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[ProcessingJobType] = mapped_column(
        processing_job_type_enum, nullable=False
    )
    status: Mapped[ProcessingJobStatus] = mapped_column(
        processing_job_status_enum,
        nullable=False,
        default=ProcessingJobStatus.PENDING,
        server_default=ProcessingJobStatus.PENDING.value,
        index=True,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    video: Mapped["Video"] = relationship(back_populates="processing_jobs")
