"""Orchestrates transforming a human-accepted Video's downloaded file into
a publication-ready output.

Split into two halves, mirroring ai_filter_service.py's shape:
- `enqueue_transform`: the fast, synchronous half a request handles
  directly -- validates the video is in a transformable state,
  short-circuits (or reclaims a stale one) if a TRANSFORM job is already
  in flight, creates a ProcessingJob(TRANSFORM, PENDING), and hands the
  job off to the Celery worker via `celery_app.send_task`.
- `execute_transform`: the actual ffmpeg normalization work, run by the
  worker (`app.workers.transform_tasks.transform_video_task`) -- re-loads
  the video and job fresh by id, since this runs in a separate process.

Transformation only ever starts from ACCEPTED: the human review decision
(video_service.accept_video) is the gate before any further pipeline
stage runs, exactly as the top-level DISCOVER -> ... -> HUMAN REVIEW ->
TRANSFORM -> PUBLISH pipeline requires -- AI approval alone is never
sufficient here, matching the same "AI never bypasses human review" rule
ai_filter_service.py already follows.
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.media.transform import TransformError, transform_video
from app.models.enums import ProcessingJobType, VideoStatus
from app.models.video import Video
from app.repositories import processing_job_repository, video_repository
from app.services.job_staleness import is_stale
from app.storage import local_storage
from app.workers.celery_app import celery_app

# A video can only be transformed once a human has accepted it (the review
# gate) -- PROCESSED/FAILED are also allowed so a transform can be re-run
# (parameter change, or retrying a previous failure); DOWNLOADED/AI_*
# statuses are deliberately excluded, since accepting is what makes a
# video eligible to move past human review at all.
_TRANSFORMABLE_STATUSES = {
    VideoStatus.ACCEPTED,
    VideoStatus.PROCESSED,
    VideoStatus.FAILED,
}


async def enqueue_transform(db: AsyncSession, video_id: uuid.UUID) -> Video:
    video = await video_repository.get_by_id(db, video_id)
    if video is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    if video.status not in _TRANSFORMABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Video cannot be transformed while in status '{video.status.value}'; "
                "it must be accepted by a human reviewer first."
            ),
        )

    active_job = await processing_job_repository.get_active_for_video(
        db, video.id, job_type=ProcessingJobType.TRANSFORM
    )
    if active_job is not None:
        threshold = get_settings().stale_job_threshold_seconds
        if is_stale(active_job, threshold_seconds=threshold):
            # The worker that picked this job up most likely crashed --
            # reclaim it (FAILED, with a clear reason) instead of letting
            # it block every future transform attempt for this video
            # forever. Falls through to enqueue a fresh job below.
            await processing_job_repository.mark_failed(
                db,
                active_job,
                f"Job timed out after {threshold}s with no progress "
                "(worker likely crashed) -- marked failed to allow retry.",
            )
        else:
            # Already queued or running -- don't enqueue a duplicate,
            # wasteful transcode.
            return video

    try:
        job = await processing_job_repository.create(
            db, video_id=video.id, job_type=ProcessingJobType.TRANSFORM
        )
    except IntegrityError:
        # Lost the race: the partial unique index on processing_jobs
        # (video_id WHERE job_type = 'transform' AND status IN
        # pending/running) caught a concurrent request that created the
        # active job first -- same pattern as ai_filter_service.
        await db.rollback()
        concurrent_job = await processing_job_repository.get_active_for_video(
            db, video_id, job_type=ProcessingJobType.TRANSFORM
        )
        if concurrent_job is not None:
            return await video_repository.get_by_id(db, video_id)
        raise

    try:
        celery_app.send_task(
            "app.workers.transform_video",
            kwargs={"video_id": str(video.id), "job_id": str(job.id)},
        )
    except Exception as exc:
        try:
            await processing_job_repository.mark_failed(
                db, job, f"Could not enqueue transform job: {exc}"
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not enqueue the transform job.",
        ) from exc

    return video


async def execute_transform(
    db: AsyncSession,
    video_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    ffmpeg_binary: str | None = None,
) -> Video:
    video = await video_repository.get_by_id(db, video_id)
    if video is None:
        raise ValueError(f"Video {video_id} not found")
    job = await processing_job_repository.get_by_id(db, job_id)
    if job is None:
        raise ValueError(f"ProcessingJob {job_id} not found")

    settings = get_settings()

    # From here on, `video` and `job` are both guaranteed to exist, so any
    # unexpected exception -- not just the ones already mapped below --
    # can and must mark them FAILED rather than leaving the job stuck
    # RUNNING forever with no error_message and no visibility outside
    # worker logs.
    try:
        await processing_job_repository.mark_running(db, job)
        video = await video_repository.update_status(db, video, VideoStatus.PROCESSING)

        try:
            if not video.local_path:
                raise TransformError("Video has no downloaded local file to transform.")
            output_path = local_storage.build_transformed_path(video.local_path)
            transform_video(
                video.local_path,
                output_path,
                max_width=settings.transform_max_width,
                max_height=settings.transform_max_height,
                crf=settings.transform_crf,
                ffmpeg_binary=ffmpeg_binary if ffmpeg_binary is not None else settings.ffmpeg_binary_path,
                timeout_seconds=settings.transform_timeout_seconds,
            )
            checksum, size = local_storage.hash_file(output_path)
        except TransformError as exc:
            video = await video_repository.update_status(db, video, VideoStatus.FAILED)
            await processing_job_repository.mark_failed(db, job, str(exc))
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        video = await video_repository.update_transform_result(
            db,
            video,
            transformed_path=str(output_path),
            transformed_checksum=checksum,
            transformed_file_size_bytes=size,
        )
        await processing_job_repository.mark_completed(db, job)
        return video
    except HTTPException:
        # Already mapped and the video/job already marked FAILED by the
        # inner handler above -- nothing more to do here.
        raise
    except Exception as exc:
        try:
            await video_repository.update_status(db, video, VideoStatus.FAILED)
            await processing_job_repository.mark_failed(db, job, f"Unexpected error: {exc}")
        except Exception:
            # Best-effort: if we can't even persist the failure (e.g. the
            # DB connection itself is the problem), don't let that second
            # failure replace/hide the original `exc` in what propagates.
            pass
        raise
