"""Video-scoped endpoints: list/retrieve for review, trigger a download,
and accept/reject an already-downloaded video.

Kept thin, same as sources.py — orchestration lives in download_service /
video_service.
"""
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.enums import VideoStatus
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
async def download_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await download_service.download_video(db, video_id)


@router.post("/{video_id}/accept", response_model=VideoRead)
async def accept_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await video_service.accept_video(db, video_id)


@router.post("/{video_id}/reject", response_model=VideoRead)
async def reject_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await video_service.reject_video(db, video_id)
