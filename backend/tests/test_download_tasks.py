"""Tests for the Celery download task (registered on the real worker via
celery_app.py's `include` list; enqueued by download_service.enqueue_download
via `celery_app.send_task`, not exercised here).

Plain sync tests: the task itself calls `asyncio.run()` internally, which
cannot be called from within an already-running event loop, so this avoids
mixing it with pytest-asyncio's per-test loop -- same approach as
test_ingestion_task.py. HTTP transport and STORAGE_PATH are monkeypatched
at the module level, same as test_videos_api.py -- no real network or
filesystem I/O outside tmp_path.
"""
import asyncio
import hashlib
import json

import httpx

import app.providers.social.instagram_scraping_client as scraping_client_module
import app.services.download_service as download_service_module
from app.core.config import get_settings
from app.db.session import async_session_factory, engine as app_engine
from app.models.enums import Platform, ProcessingJobStatus, ProcessingJobType, VideoStatus
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.source import Source
from app.models.video import Video
from app.workers.celery_app import celery_app
from app.workers.download_tasks import download_video_task

PERMALINK = "https://www.instagram.com/p/abc123/"
CDN_URL = "https://cdn.example.com/video.mp4"
VIDEO_BYTES = b"fake video file bytes"


def _patch_transport(monkeypatch, handler) -> None:
    real_async_client = httpx.AsyncClient

    def fake_async_client(*args, **kwargs):
        return real_async_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(scraping_client_module.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(download_service_module.httpx, "AsyncClient", fake_async_client)


def _patch_storage_path(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    get_settings.cache_clear()


def test_download_video_task_is_registered():
    assert "app.workers.download_video" in celery_app.tasks


def test_download_video_task_delegates_to_execute_download(monkeypatch, tmp_path):
    async def _setup() -> tuple[str, str]:
        async with async_session_factory() as db:
            partner = Partner(name="Celery Download Task Test Partner")
            db.add(partner)
            await db.commit()

            source = Source(
                partner_id=partner.id,
                platform=Platform.INSTAGRAM,
                profile_url="https://www.instagram.com/acmehandle/",
                external_id="acmehandle",
                is_active=True,
            )
            db.add(source)
            await db.commit()

            video = Video(
                source_id=source.id,
                external_id="1",
                source_url=PERMALINK,
                status=VideoStatus.QUEUED,
            )
            db.add(video)
            await db.commit()

            job = ProcessingJob(
                video_id=video.id,
                job_type=ProcessingJobType.DOWNLOAD,
                status=ProcessingJobStatus.PENDING,
            )
            db.add(job)
            await db.commit()

            return str(video.id), str(job.id)

    video_id, job_id = asyncio.run(_setup())
    # `_setup()`'s connection is bound to the loop `asyncio.run()` just
    # closed; dispose it so the task's own `asyncio.run()` call (a fresh
    # loop) doesn't try to reuse a pooled connection tied to a dead loop.
    asyncio.run(app_engine.dispose())

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == PERMALINK:
            shared_data = {
                "entry_data": {
                    "PostPage": [
                        {"graphql": {"shortcode_media": {"is_video": True, "video_url": CDN_URL}}}
                    ]
                }
            }
            return httpx.Response(
                200, text=f"<script>window._sharedData = {json.dumps(shared_data)};</script>"
            )
        if str(request.url) == CDN_URL:
            return httpx.Response(200, content=VIDEO_BYTES, headers={"content-type": "video/mp4"})
        raise AssertionError(f"unexpected request to {request.url}")

    _patch_storage_path(monkeypatch, tmp_path)
    _patch_transport(monkeypatch, handler)

    try:
        result = download_video_task.run(video_id, job_id)
    finally:
        get_settings.cache_clear()
        asyncio.run(app_engine.dispose())

    assert result["status"] == "downloaded"
    assert result["checksum"] == hashlib.sha256(VIDEO_BYTES).hexdigest()
