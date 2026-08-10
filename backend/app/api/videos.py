"""Video-scoped endpoints: list/retrieve for review, enqueue a download,
list a video's processing jobs, and accept/reject an already-downloaded
video.

Kept thin, same as sources.py — orchestration lives in download_service /
video_service.
"""
import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.enums import VideoStatus
from app.schemas.processing_job import ProcessingJobRead
from app.schemas.video import VideoRead
from app.services import download_service, video_service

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


@router.get("/{video_id}/jobs", response_model=list[ProcessingJobRead])
async def list_video_jobs(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    video = await video_service.get_video_or_404(db, video_id)
    return sorted(video.processing_jobs, key=lambda job: job.created_at, reverse=True)


@router.post("/{video_id}/accept", response_model=VideoRead)
async def accept_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await video_service.accept_video(db, video_id)


@router.post("/{video_id}/reject", response_model=VideoRead)
async def reject_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await video_service.reject_video(db, video_id)
