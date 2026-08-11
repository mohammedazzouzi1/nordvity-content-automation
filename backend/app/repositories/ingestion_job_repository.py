"""Data-access functions for IngestionJob."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ProcessingJobStatus
from app.models.ingestion_job import IngestionJob

_ACTIVE_STATUSES = (ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING)


async def get_by_id(db: AsyncSession, job_id: uuid.UUID) -> IngestionJob | None:
    return await db.get(IngestionJob, job_id)


async def get_active_for_source(db: AsyncSession, source_id: uuid.UUID) -> IngestionJob | None:
    result = await db.execute(
        select(IngestionJob)
        .where(IngestionJob.source_id == source_id, IngestionJob.status.in_(_ACTIVE_STATUSES))
        .order_by(IngestionJob.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def create(db: AsyncSession, *, source_id: uuid.UUID) -> IngestionJob:
    job = IngestionJob(source_id=source_id, status=ProcessingJobStatus.PENDING)
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


async def mark_running(db: AsyncSession, job: IngestionJob) -> IngestionJob:
    job.status = ProcessingJobStatus.RUNNING
    job.started_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(job)
    return job


async def mark_completed(
    db: AsyncSession,
    job: IngestionJob,
    *,
    discovered_count: int,
    created_count: int,
    duplicate_count: int,
    failed_count: int,
) -> IngestionJob:
    job.status = ProcessingJobStatus.COMPLETED
    job.completed_at = datetime.now(timezone.utc)
    job.discovered_count = discovered_count
    job.created_count = created_count
    job.duplicate_count = duplicate_count
    job.failed_count = failed_count
    await db.commit()
    await db.refresh(job)
    return job


async def mark_failed(db: AsyncSession, job: IngestionJob, error_message: str) -> IngestionJob:
    job.status = ProcessingJobStatus.FAILED
    job.completed_at = datetime.now(timezone.utc)
    job.error_message = error_message
    await db.commit()
    await db.refresh(job)
    return job
