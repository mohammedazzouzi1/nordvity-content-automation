"""Celery task that actually performs a source ingestion run.

Enqueued by `ingestion_service.enqueue_ingestion` via `celery_app.send_task`
(by task name -- not imported/called directly from there, which would
create a circular import since this module imports `ingestion_service` to
do the real work). Already registered on the real worker via
`celery_app.py`'s `include` list.
"""
import asyncio
import uuid
from typing import Any

from app.db.session import async_session_factory
from app.services import ingestion_service
from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.ingest_source")
def ingest_source_task(source_id: str, job_id: str) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        async with async_session_factory() as db:
            summary = await ingestion_service.execute_ingestion(
                db, uuid.UUID(source_id), uuid.UUID(job_id)
            )
            return summary.model_dump(mode="json")

    return asyncio.run(_run())
