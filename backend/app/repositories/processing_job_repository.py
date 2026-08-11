"""Data-access functions for ProcessingJob."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ProcessingJobStatus, ProcessingJobType
from app.models.processing_job import ProcessingJob

_ACTIVE_STATUSES = (ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING)


async def get_by_id(db: AsyncSession, job_id: uuid.UUID) -> ProcessingJob | None:
    return await db.get(ProcessingJob, job_id)


async def get_active_for_video(
    db: AsyncSession, video_id: uuid.UUID, *, job_type: ProcessingJobType
) -> ProcessingJob | None:
    """The most recent PENDING/RUNNING job of `job_type` for this video, if
    any -- used by ai_filter_service to avoid enqueueing a duplicate FILTER
    job while one is already in flight (download's equivalent check reads
    Video.status directly instead, since download sets a dedicated
    QUEUED/DOWNLOADING status on enqueue; FILTER has no such video-status
    marker, so this queries the job table directly instead, same as
    IngestionJob.get_active_for_source)."""
    result = await db.execute(
        select(ProcessingJob)
        .where(
            ProcessingJob.video_id == video_id,
            ProcessingJob.job_type == job_type,
            ProcessingJob.status.in_(_ACTIVE_STATUSES),
        )
        .order_by(ProcessingJob.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def create(
    db: AsyncSession, *, video_id: uuid.UUID, job_type: ProcessingJobType
) -> ProcessingJob:
    job = ProcessingJob(
        video_id=video_id,
        job_type=job_type,
        status=ProcessingJobStatus.PENDING,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


async def mark_running(db: AsyncSession, job: ProcessingJob) -> ProcessingJob:
    job.status = ProcessingJobStatus.RUNNING
    job.started_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(job)
    return job


async def mark_completed(db: AsyncSession, job: ProcessingJob) -> ProcessingJob:
    job.status = ProcessingJobStatus.COMPLETED
    job.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(job)
    return job


async def mark_failed(
    db: AsyncSession, job: ProcessingJob, error_message: str
) -> ProcessingJob:
    job.status = ProcessingJobStatus.FAILED
    job.completed_at = datetime.now(timezone.utc)
    job.error_message = error_message
    await db.commit()
    await db.refresh(job)
    return job
