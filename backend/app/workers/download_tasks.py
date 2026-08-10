"""Celery task wrapping the download service.

Not wired into any endpoint yet — `POST /api/v1/videos/{id}/download` still
runs the download synchronously within the request, mirroring
`ingestion_tasks.py`'s reasoning exactly: this task is the extension point
for running downloads asynchronously (e.g. from a future scheduler/queue),
added now only because Celery/Redis infrastructure already exists.
"""
import asyncio
import uuid
from typing import Any

from app.db.session import async_session_factory
from app.schemas.video import VideoRead
from app.services import download_service
from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.download_video")
def download_video_task(video_id: str) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        async with async_session_factory() as db:
            video = await download_service.download_video(db, uuid.UUID(video_id))
            return VideoRead.model_validate(video).model_dump(mode="json")

    return asyncio.run(_run())
