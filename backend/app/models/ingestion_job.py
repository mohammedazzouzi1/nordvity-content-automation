"""IngestionJob: tracks an asynchronous content-discovery run for a Source.

Deliberately a separate model from ProcessingJob, not a generalization of
it: every ProcessingJob job_type (download/filter/transform) is inherently
about one already-known Video (non-nullable video_id FK); ingestion is
source-scoped and *produces* videos rather than being about one, so it
doesn't fit that FK. Reuses ProcessingJobStatus (PENDING/RUNNING/COMPLETED/
FAILED) since the state machine is identical; doesn't need a job_type
column since there's only one kind of source-scoped job.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import ProcessingJobStatus, processing_job_status_enum

if TYPE_CHECKING:
    from app.models.source import Source


class IngestionJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ingestion_jobs"

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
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

    # Populated on successful completion -- mirrors IngestionSummary exactly.
    discovered_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duplicate_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failed_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    source: Mapped["Source"] = relationship(back_populates="ingestion_jobs")
