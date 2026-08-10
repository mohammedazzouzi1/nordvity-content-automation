"""Video-scoped endpoints: trigger a download for an already-discovered video.

Kept thin, same as sources.py — orchestration lives in download_service.
"""
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.video import VideoRead
from app.services import download_service

router = APIRouter(prefix="/api/v1/videos", tags=["videos"])


@router.post("/{video_id}/download", response_model=VideoRead)
async def download_video(video_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await download_service.download_video(db, video_id)
