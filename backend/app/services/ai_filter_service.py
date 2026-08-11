"""Orchestrates AI-evaluating an already-downloaded Video's content.

Split into two halves, mirroring download_service.py's shape:
- `enqueue_ai_filter`: the fast, synchronous half a request handles
  directly -- validates the video is in a filterable state, short-circuits
  if a FILTER job is already in flight, creates a ProcessingJob(FILTER,
  PENDING), and hands the job off to the Celery worker via
  `celery_app.send_task` (by task name, not a direct import of
  `ai_filter_tasks` -- that module imports this one to run the work, so
  importing it back here would be circular).
- `execute_ai_filter`: the actual frame-extraction + AI-evaluation work,
  run by the worker (`app.workers.ai_filter_tasks.filter_video_task`) --
  re-loads the video and job fresh by id, since this runs in a separate
  process.

AI filtering never bypasses human review: whatever decision comes back
(including AI_FAILED) only changes Video.status among the AI_* values --
never directly to ACCEPTED/REJECTED. video_service._REVIEWABLE_STATUSES
already accepts every AI_* status as a valid starting point for a human
accept/reject decision.
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.media.frame_extraction import FrameExtractionError, extract_frames
from app.models.enums import AIDecision, ProcessingJobType, VideoStatus
from app.models.video import Video
from app.providers.ai.base import (
    AIProvider,
    AIProviderAuthenticationError,
    AIProviderConfigurationError,
    AIProviderDataError,
    AIProviderError,
    AIProviderUnavailableError,
)
from app.providers.ai.registry import get_ai_provider
from app.repositories import ai_evaluation_repository, processing_job_repository, video_repository
from app.services.job_staleness import is_stale
from app.workers.celery_app import celery_app

# A video is eligible for (re-)filtering once it's been downloaded and
# hasn't yet received a final human decision -- accept/reject is
# authoritative and closes out this pipeline stage regardless of what AI
# said, or whether AI ran at all.
_FILTERABLE_STATUSES = {
    VideoStatus.DOWNLOADED,
    VideoStatus.AI_APPROVED,
    VideoStatus.AI_REJECTED,
    VideoStatus.AI_REVIEW_REQUIRED,
    VideoStatus.AI_FAILED,
}

_DECISION_TO_STATUS = {
    AIDecision.APPROVED: VideoStatus.AI_APPROVED,
    AIDecision.REJECTED: VideoStatus.AI_REJECTED,
    AIDecision.REVIEW_REQUIRED: VideoStatus.AI_REVIEW_REQUIRED,
    AIDecision.FAILED: VideoStatus.AI_FAILED,
}


async def enqueue_ai_filter(db: AsyncSession, video_id: uuid.UUID) -> Video:
    video = await video_repository.get_by_id(db, video_id)
    if video is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    if video.status not in _FILTERABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Video cannot be AI filtered while in status '{video.status.value}'; "
                "it must be downloaded, and not yet reviewed by a human."
            ),
        )

    active_job = await processing_job_repository.get_active_for_video(
        db, video.id, job_type=ProcessingJobType.FILTER
    )
    if active_job is not None:
        threshold = get_settings().stale_job_threshold_seconds
        if is_stale(active_job, threshold_seconds=threshold):
            # The worker that picked this job up most likely crashed --
            # reclaim it (FAILED, with a clear reason) instead of letting
            # it block every future filter attempt for this video forever.
            # Falls through to enqueue a fresh job below.
            await processing_job_repository.mark_failed(
                db,
                active_job,
                f"Job timed out after {threshold}s with no progress "
                "(worker likely crashed) -- marked failed to allow retry.",
            )
        else:
            # Already queued or running -- don't enqueue a duplicate,
            # wasteful (paid, per-call) AI evaluation.
            return video

    try:
        job = await processing_job_repository.create(
            db, video_id=video.id, job_type=ProcessingJobType.FILTER
        )
    except IntegrityError:
        # Lost the race: the partial unique index on processing_jobs
        # (video_id WHERE job_type = 'filter' AND status IN
        # pending/running) caught a concurrent request that created the
        # active job first, in the gap between our check above and this
        # insert. The DB is the final word here -- same pattern already
        # used by ingestion_service.enqueue_ingestion.
        await db.rollback()
        # `db.rollback()` expires every object in the session, so `video`
        # can no longer be safely attribute-accessed here (that would
        # trigger a synchronous lazy-reload outside an async context) --
        # use the function's own `video_id` parameter instead, which never
        # depended on the ORM object's state.
        concurrent_job = await processing_job_repository.get_active_for_video(
            db, video_id, job_type=ProcessingJobType.FILTER
        )
        if concurrent_job is not None:
            return await video_repository.get_by_id(db, video_id)
        # The constraint fired but no active job is visible on re-query --
        # genuinely unexpected. Don't invent a response for it; let it
        # surface honestly.
        raise

    try:
        celery_app.send_task(
            "app.workers.filter_video",
            kwargs={"video_id": str(video.id), "job_id": str(job.id)},
        )
    except Exception as exc:
        # The job is already committed as PENDING -- leave an inspectable
        # trail instead of a job stuck in PENDING forever.
        try:
            await processing_job_repository.mark_failed(
                db, job, f"Could not enqueue AI filter job: {exc}"
            )
        except Exception:
            # Best-effort: if we can't even persist the failure, don't let
            # that secondary failure replace the intended, clean 503 below.
            pass
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not enqueue the AI filter job.",
        ) from exc

    return video


async def execute_ai_filter(
    db: AsyncSession,
    video_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    provider: AIProvider | None = None,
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

        try:
            if not video.local_path:
                raise FrameExtractionError("Video has no local file to evaluate.")
            frames = extract_frames(
                video.local_path,
                count=settings.ai_filter_frame_count,
                ffmpeg_binary=settings.ffmpeg_binary_path,
                ffprobe_binary=settings.ffprobe_binary_path,
            )
            active_provider = provider or get_ai_provider()
            result = await active_provider.evaluate(
                frames=frames,
                caption=video.caption,
                platform=video.source.platform,
                criteria=settings.ai_filter_brand_criteria,
            )
        except (FrameExtractionError, AIProviderError) as exc:
            await ai_evaluation_repository.create(
                db,
                video_id=video.id,
                decision=AIDecision.FAILED,
                confidence=None,
                relevance_score=None,
                quality_score=None,
                brand_suitability_score=None,
                content_suitability_score=None,
                reasoning=str(exc),
                provider=provider.provider_name if provider else settings.ai_provider,
                model=settings.ai_model,
            )
            video = await video_repository.update_status(db, video, VideoStatus.AI_FAILED)
            await processing_job_repository.mark_failed(db, job, str(exc))
            raise _map_ai_error(exc) from exc

        decision = result.decision
        if result.confidence < settings.ai_filter_confidence_threshold:
            # Deterministic safety net: a low-confidence approved/rejected
            # call from the model never silently skips human review.
            decision = AIDecision.REVIEW_REQUIRED

        await ai_evaluation_repository.create(
            db,
            video_id=video.id,
            decision=decision,
            confidence=result.confidence,
            relevance_score=result.relevance_score,
            quality_score=result.quality_score,
            brand_suitability_score=result.brand_suitability_score,
            content_suitability_score=result.content_suitability_score,
            reasoning=result.reasoning,
            provider=active_provider.provider_name,
            model=result.model,
        )
        video = await video_repository.update_status(db, video, _DECISION_TO_STATUS[decision])
        await processing_job_repository.mark_completed(db, job)
        return video
    except HTTPException:
        # Already mapped and the video/job already marked FAILED by the
        # inner handler above -- nothing more to do here.
        raise
    except Exception as exc:
        try:
            await video_repository.update_status(db, video, VideoStatus.AI_FAILED)
            await processing_job_repository.mark_failed(db, job, f"Unexpected error: {exc}")
        except Exception:
            # Best-effort: if we can't even persist the failure (e.g. the
            # DB connection itself is the problem), don't let that second
            # failure replace/hide the original `exc` in what propagates.
            pass
        raise


def _map_ai_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FrameExtractionError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, AIProviderConfigurationError):
        return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    if isinstance(exc, AIProviderAuthenticationError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, AIProviderUnavailableError):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, AIProviderDataError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
