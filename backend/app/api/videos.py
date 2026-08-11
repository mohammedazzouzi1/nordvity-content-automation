"""Video-scoped endpoints: list/retrieve for review, enqueue a download,
list a video's processing jobs, and accept/reject an already-downloaded
video.

Kept thin, same as sources.py — orchestration lives in download_service /
video_service.
"""
import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.enums import VideoStatus
from app.schemas.ai_evaluation import AIEvaluationRead
from app.schemas.processing_job import ProcessingJobRead
from app.schemas.video import VideoRead
from app.services import ai_filter_service, download_service, transform_service, video_service

router = APIRouter(prefix="/api/v1/videos", tags=["videos"])


@router.get("", response_model=list[VideoRead])
async def list_videos(
    status: VideoStatus | None = None,
    source_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await video_service.list_videos(
        db, status=status, source_id=source_id, limit=limit, offset=offset
    )


@router.get("/{video_id}", response_model=VideoRead)
async def get_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await video_service.get_video_or_404(db, video_id)


@router.post("/{video_id}/download", response_model=VideoRead)
async def download_video(
    video_id: uuid.UUID, response: Response, db: AsyncSession = Depends(get_db)
):
    video = await download_service.enqueue_download(db, video_id)
    # A file already existing (no work was queued) is the only 200 case;
    # freshly queued or already in-flight are both 202.
    already_has_file = video.status in {
        VideoStatus.DOWNLOADED,
        VideoStatus.ACCEPTED,
        VideoStatus.REJECTED,
    }
    response.status_code = status.HTTP_200_OK if already_has_file else status.HTTP_202_ACCEPTED
    return video


@router.get("/{video_id}/file")
async def get_video_file(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    # FileResponse (Starlette) natively supports HTTP Range requests, so
    # the dashboard's <video> element can seek/scrub without any extra
    # code here.
    file_path = await video_service.get_video_file_path_or_404(db, video_id)
    return FileResponse(file_path)


@router.get("/{video_id}/transformed-file")
async def get_video_transformed_file(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    file_path = await video_service.get_video_transformed_file_path_or_404(db, video_id)
    return FileResponse(file_path)


@router.post("/{video_id}/transform", response_model=VideoRead, status_code=status.HTTP_202_ACCEPTED)
async def transform_video_endpoint(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    # Always 202, same reasoning as POST /videos/{id}/filter: unlike
    # download, there's no "already have the result, use it now" case --
    # a completed transform is a historical record and re-transforming is
    # always a legitimate, safe thing to trigger again.
    return await transform_service.enqueue_transform(db, video_id)


@router.get("/{video_id}/jobs", response_model=list[ProcessingJobRead])
async def list_video_jobs(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    video = await video_service.get_video_or_404(db, video_id)
    return sorted(video.processing_jobs, key=lambda job: job.created_at, reverse=True)


@router.post("/{video_id}/filter", response_model=VideoRead, status_code=status.HTTP_202_ACCEPTED)
async def filter_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    # Always 202, same reasoning as POST /sources/{id}/ingest: unlike
    # download, there's no "already have the result, use it now" case --
    # a completed evaluation is a historical record and re-filtering is
    # always a legitimate, safe thing to trigger again.
    return await ai_filter_service.enqueue_ai_filter(db, video_id)


@router.get("/{video_id}/ai-evaluations", response_model=list[AIEvaluationRead])
async def list_video_ai_evaluations(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    video = await video_service.get_video_or_404(db, video_id)
    # Already newest-first (Video.ai_evaluations' relationship order_by).
    return video.ai_evaluations


@router.post("/{video_id}/accept", response_model=VideoRead)
async def accept_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await video_service.accept_video(db, video_id)


@router.post("/{video_id}/reject", response_model=VideoRead)
async def reject_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await video_service.reject_video(db, video_id)
