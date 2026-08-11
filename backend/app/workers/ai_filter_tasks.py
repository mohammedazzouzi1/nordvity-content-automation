"""Celery task that actually performs AI content filtering for a Video.

Enqueued by `ai_filter_service.enqueue_ai_filter` via `celery_app.send_task`
(by task name -- not imported/called directly from there, which would
create a circular import since this module imports `ai_filter_service` to
do the real work). Registered on the real worker via `celery_app.py`'s
`include` list.
"""
import asyncio
import uuid
from typing import Any

from app.db.session import async_session_factory
from app.schemas.video import VideoRead
from app.services import ai_filter_service
from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.filter_video")
def filter_video_task(video_id: str, job_id: str) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        async with async_session_factory() as db:
            video = await ai_filter_service.execute_ai_filter(
                db, uuid.UUID(video_id), uuid.UUID(job_id)
            )
            return VideoRead.model_validate(video).model_dump(mode="json")

    return asyncio.run(_run())
