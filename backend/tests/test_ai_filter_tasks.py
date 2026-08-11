"""Tests for the Celery AI filter task (registered on the real worker via
celery_app.py's `include` list; enqueued by
ai_filter_service.enqueue_ai_filter via `celery_app.send_task`, not
exercised here).

Plain sync tests: the task itself calls `asyncio.run()` internally, which
cannot be called from within an already-running event loop, so this avoids
mixing it with pytest-asyncio's per-test loop -- same approach as
test_download_tasks.py. Frame extraction and the AI provider are both
monkeypatched at the module level (the two real external boundaries this
task would otherwise touch -- ffmpeg and the Anthropic API) so this test
needs neither ffmpeg installed nor network access, same spirit as
test_download_tasks.py faking the HTTP transport rather than hitting a
real CDN.
"""
import asyncio

from app.db.session import async_session_factory, engine as app_engine
from app.models.enums import (
    AIDecision,
    Platform,
    ProcessingJobStatus,
    ProcessingJobType,
    VideoStatus,
)
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.source import Source
from app.models.video import Video
from app.providers.ai.base import AIEvaluationResult
from app.services import ai_filter_service as ai_filter_service_module
from app.workers.ai_filter_tasks import filter_video_task
from app.workers.celery_app import celery_app


def _patch_pipeline(monkeypatch) -> None:
    monkeypatch.setattr(
        ai_filter_service_module, "extract_frames", lambda *args, **kwargs: [b"fake-frame-bytes"]
    )

    class _FakeProvider:
        provider_name = "fake"

        async def evaluate(self, *, frames, caption, platform, criteria):
            return AIEvaluationResult(
                decision=AIDecision.APPROVED,
                confidence=0.95,
                relevance_score=0.8,
                quality_score=0.8,
                brand_suitability_score=0.9,
                content_suitability_score=0.9,
                reasoning="Looks fine.",
                model="claude-sonnet-5",
            )

    monkeypatch.setattr(ai_filter_service_module, "get_ai_provider", lambda: _FakeProvider())


def test_filter_video_task_is_registered():
    assert "app.workers.filter_video" in celery_app.tasks


def test_filter_video_task_delegates_to_execute_ai_filter(monkeypatch, db_session):
    # `db_session` isn't used directly (the task manages its own session,
    # like `_setup()` below does) -- it's included purely for its fixture
    # teardown, which truncates every table afterward. Without it, the
    # ai_approved-status row this test creates directly via async_session_factory
    # would survive into the session-scoped `apply_migrations` fixture's
    # final `downgrade to base`, which fails: the AI video statuses
    # migration's downgrade cannot convert a row still holding one of the
    # four new enum values (by design -- same as ce09941570ff).

    async def _setup() -> tuple[str, str]:
        async with async_session_factory() as db:
            partner = Partner(name="Celery AI Filter Task Test Partner")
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
                status=VideoStatus.DOWNLOADED,
                local_path="/tmp/does-not-need-to-exist.mp4",
            )
            db.add(video)
            await db.commit()

            job = ProcessingJob(
                video_id=video.id,
                job_type=ProcessingJobType.FILTER,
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

    _patch_pipeline(monkeypatch)

    try:
        result = filter_video_task.run(video_id, job_id)
    finally:
        asyncio.run(app_engine.dispose())

    assert result["status"] == "ai_approved"
    assert result["latest_ai_evaluation"]["decision"] == "approved"
    assert result["latest_ai_evaluation"]["provider"] == "fake"
