"""Data-access functions for ProcessingJob."""
import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ProcessingJobStatus, ProcessingJobType
from app.models.processing_job import ProcessingJob


async def get_by_id(db: AsyncSession, job_id: uuid.UUID) -> ProcessingJob | None:
    return await db.get(ProcessingJob, job_id)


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
