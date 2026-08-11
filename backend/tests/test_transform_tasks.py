"""Tests for the Celery transform task (registered on the real worker via
celery_app.py's `include` list; enqueued by
transform_service.enqueue_transform via `celery_app.send_task`, not
exercised here).

Plain sync test, same approach as test_ai_filter_tasks.py/
test_download_tasks.py. ffmpeg is the one real external boundary this task
touches -- run for real here (skipped if unavailable), unlike
test_ai_filter_tasks.py which fakes its equivalent boundary, since a fake
transform would prove nothing about whether the real ffmpeg invocation
this task depends on actually works end to end.
"""
import asyncio
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.db.session import async_session_factory, engine as app_engine
from app.models.enums import Platform, ProcessingJobStatus, ProcessingJobType, VideoStatus
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.source import Source
from app.models.video import Video
from app.workers.celery_app import celery_app
from app.workers.transform_tasks import transform_video_task

FFMPEG = os.environ.get("FFMPEG_BINARY_PATH") or shutil.which("ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BINARY_PATH") or shutil.which("ffprobe")

pytestmark = pytest.mark.skipif(
    not FFMPEG or not FFPROBE, reason="ffmpeg/ffprobe not available on this host"
)


def test_transform_video_task_is_registered():
    assert "app.workers.transform_video" in celery_app.tasks


def test_transform_video_task_delegates_to_execute_transform(monkeypatch, tmp_path, db_session):
    # `db_session` isn't used directly -- included purely for its fixture
    # teardown (truncates every table afterward), same reasoning as
    # test_ai_filter_tasks.py's equivalent.
    video_path = tmp_path / "video.mp4"
    subprocess.run(
        [
            FFMPEG, "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
            "-pix_fmt", "yuv420p", "-y", str(video_path),
        ],
        capture_output=True, check=True, timeout=30,
    )

    async def _setup() -> tuple[str, str]:
        async with async_session_factory() as db:
            partner = Partner(name="Celery Transform Task Test Partner")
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
                source_url="https://www.instagram.com/p/abc123/",
                status=VideoStatus.ACCEPTED,
                local_path=str(video_path),
            )
            db.add(video)
            await db.commit()

            job = ProcessingJob(
                video_id=video.id,
                job_type=ProcessingJobType.TRANSFORM,
                status=ProcessingJobStatus.PENDING,
            )
            db.add(job)
            await db.commit()

            return str(video.id), str(job.id)

    video_id, job_id = asyncio.run(_setup())
    asyncio.run(app_engine.dispose())

    monkeypatch.setenv("FFMPEG_BINARY_PATH", FFMPEG)
    monkeypatch.setenv("FFPROBE_BINARY_PATH", FFPROBE)
    get_settings.cache_clear()

    try:
        result = transform_video_task.run(video_id, job_id)
    finally:
        get_settings.cache_clear()
        asyncio.run(app_engine.dispose())

    assert result["status"] == "processed"
    assert result["transformed_path"] is not None
    assert Path(result["transformed_path"]).exists()
