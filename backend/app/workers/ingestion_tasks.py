"""Celery task wrapping the ingestion service.

Not wired into any endpoint yet — `POST /api/v1/sources/{id}/ingest` still
runs ingestion synchronously within the request, since building a job
tracking/status system is out of scope for this milestone. This task is
the extension point for running ingestion asynchronously (e.g. from a
future scheduler), added now only because Celery/Redis infrastructure
already exists from Milestone 2.
"""
import asyncio
import uuid
from typing import Any

from app.db.session import async_session_factory
from app.services import ingestion_service
from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.ingest_source")
def ingest_source_task(source_id: str) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        async with async_session_factory() as db:
            summary = await ingestion_service.ingest_source(db, uuid.UUID(source_id))
            return summary.model_dump(mode="json")

    return asyncio.run(_run())
