"""Tests for the Celery ingestion task (registered on the real worker via
celery_app.py's `include` list; enqueued by ingestion_service.enqueue_ingestion
via `celery_app.send_task`, not exercised here).

Plain sync tests: the task itself calls `asyncio.run()` internally, which
cannot be called from within an already-running event loop, so this avoids
mixing it with pytest-asyncio's per-test loop.
"""
import asyncio

import pytest
from fastapi import HTTPException

from app.db.session import async_session_factory, engine as app_engine
from app.models.enums import Platform, ProcessingJobStatus
from app.models.ingestion_job import IngestionJob
from app.models.partner import Partner
from app.models.source import Source
from app.workers.celery_app import celery_app
from app.workers.ingestion_tasks import ingest_source_task


def test_ingest_source_task_is_registered():
    assert "app.workers.ingest_source" in celery_app.tasks


def test_ingest_source_task_delegates_to_ingestion_service():
    async def _setup() -> tuple[str, str]:
        async with async_session_factory() as db:
            partner = Partner(name="Celery Task Test Partner")
            db.add(partner)
            await db.commit()
            source = Source(
                partner_id=partner.id,
                platform=Platform.TIKTOK,
                profile_url="https://www.tiktok.com/@acme",
                is_active=True,
            )
            db.add(source)
            await db.commit()

            job = IngestionJob(source_id=source.id, status=ProcessingJobStatus.PENDING)
            db.add(job)
            await db.commit()

            return str(source.id), str(job.id)

    source_id, job_id = asyncio.run(_setup())
    # `_setup()`'s connection is bound to the loop `asyncio.run()` just
    # closed; dispose it so the task's own `asyncio.run()` call (a fresh
    # loop) doesn't try to reuse a pooled connection tied to a dead loop.
    asyncio.run(app_engine.dispose())
    try:
        # No real TikTok integration exists yet, so the task must surface
        # the same controlled error the API does, not fake data.
        with pytest.raises(HTTPException) as exc_info:
            ingest_source_task.run(source_id, job_id)
        assert exc_info.value.status_code == 501
    finally:
        asyncio.run(app_engine.dispose())
