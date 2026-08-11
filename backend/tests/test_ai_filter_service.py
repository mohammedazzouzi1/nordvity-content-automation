"""Tests for ai_filter_service, split across its two halves:

- enqueue_ai_filter: the fast synchronous half (job creation, handing off to
  Celery via `celery_app.send_task`, mocked here -- no real broker, matching
  this codebase's convention of never depending on live infra in tests).
- execute_ai_filter: the actual frame-extraction + AI-evaluation work.
  Frame extraction runs against a real, tiny ffmpeg-generated video under
  tmp_path (same posture as test_frame_extraction.py -- skipped if
  ffmpeg/ffprobe aren't available); the AI provider itself is a fake test
  double (FakeAIProvider), matching how download tests fake the social
  provider rather than hitting anything real.
"""
import os
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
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
from app.providers.ai.base import (
    AIEvaluationResult,
    AIProvider,
    AIProviderDataError,
    AIProviderUnavailableError,
)
from app.repositories import processing_job_repository, video_repository
from app.services import ai_filter_service
from app.workers.celery_app import celery_app

FFMPEG = os.environ.get("FFMPEG_BINARY_PATH") or shutil.which("ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BINARY_PATH") or shutil.which("ffprobe")

pytestmark = pytest.mark.skipif(
    not FFMPEG or not FFPROBE, reason="ffmpeg/ffprobe not available on this host"
)

NON_FILTERABLE_STATUSES = [
    VideoStatus.DISCOVERED,
    VideoStatus.QUEUED,
    VideoStatus.DOWNLOADING,
    VideoStatus.PROCESSING,
    VideoStatus.PROCESSED,
    VideoStatus.FAILED,
    VideoStatus.ACCEPTED,
    VideoStatus.REJECTED,
]
FILTERABLE_STATUSES = [
    VideoStatus.DOWNLOADED,
    VideoStatus.AI_APPROVED,
    VideoStatus.AI_REJECTED,
    VideoStatus.AI_REVIEW_REQUIRED,
    VideoStatus.AI_FAILED,
]


class FakeAIProvider(AIProvider):
    provider_name = "fake"

    def __init__(self, *, result: AIEvaluationResult | None = None, error: Exception | None = None):
        self._result = result
        self._error = error

    async def evaluate(self, *, frames, caption, platform, criteria):
        if self._error is not None:
            raise self._error
        assert frames  # real frames were actually extracted and passed through
        return self._result


class _UnexpectedlyBrokenAIProvider(AIProvider):
    """Raises a plain, non-AIProviderError exception -- not something the
    inner `except (FrameExtractionError, AIProviderError)` handler in
    execute_ai_filter maps, so only the outer catch-all can be responsible
    for marking the job/video FAILED."""

    provider_name = "broken"

    async def evaluate(self, *, frames, caption, platform, criteria):
        raise RuntimeError("boom")


def _approved_result(confidence: float = 0.9) -> AIEvaluationResult:
    return AIEvaluationResult(
        decision=AIDecision.APPROVED,
        confidence=confidence,
        relevance_score=0.8,
        quality_score=0.7,
        brand_suitability_score=0.9,
        content_suitability_score=0.95,
        reasoning="Looks good.",
        model="claude-sonnet-5",
    )


async def _make_source(db_session) -> Source:
    partner = Partner(name="AI Filter Test Partner")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=Platform.INSTAGRAM,
        profile_url="https://www.instagram.com/acmehandle/",
        external_id="acmehandle",
        is_active=True,
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)
    return source


def _make_test_video_file(tmp_path: Path) -> str:
    video_path = tmp_path / "video.mp4"
    subprocess.run(
        [
            FFMPEG,
            "-f", "lavfi",
            "-i", "testsrc=duration=2:size=64x64:rate=10",
            "-pix_fmt", "yuv420p",
            "-y",
            str(video_path),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )
    return str(video_path)


async def _make_video(db_session, source: Source, tmp_path: Path, *, status=VideoStatus.DOWNLOADED, **post_hoc) -> uuid.UUID:
    video = await video_repository.create(
        db_session,
        source_id=source.id,
        external_id="1",
        source_url="https://www.instagram.com/p/abc123/",
    )
    video.status = status
    video.local_path = _make_test_video_file(tmp_path)
    for key, value in post_hoc.items():
        setattr(video, key, value)
    await db_session.commit()
    await db_session.refresh(video)
    return video.id


async def _job_for(db_session, video_id: uuid.UUID, job_type=ProcessingJobType.FILTER) -> ProcessingJob:
    result = await db_session.execute(
        select(ProcessingJob).where(
            ProcessingJob.video_id == video_id, ProcessingJob.job_type == job_type
        )
    )
    return result.scalar_one()


# --- enqueue_ai_filter --------------------------------------------------


async def test_enqueue_ai_filter_creates_job_and_leaves_video_status_unchanged(
    db_session, monkeypatch, tmp_path
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)

    calls = []
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: calls.append((name, kwargs)))

    video = await ai_filter_service.enqueue_ai_filter(db_session, video_id)

    assert video.status == VideoStatus.DOWNLOADED
    job = await _job_for(db_session, video_id)
    assert job.job_type == ProcessingJobType.FILTER
    assert job.status == ProcessingJobStatus.PENDING
    assert calls == [("app.workers.filter_video", {"video_id": str(video_id), "job_id": str(job.id)})]


@pytest.mark.parametrize("initial_status", FILTERABLE_STATUSES)
async def test_enqueue_ai_filter_allowed_from_every_filterable_status(
    db_session, monkeypatch, tmp_path, initial_status
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path, status=initial_status)

    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: None)

    video = await ai_filter_service.enqueue_ai_filter(db_session, video_id)
    assert video.status == initial_status  # unchanged by enqueue


@pytest.mark.parametrize("initial_status", NON_FILTERABLE_STATUSES)
async def test_enqueue_ai_filter_rejects_non_filterable_status(
    db_session, tmp_path, initial_status
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path, status=initial_status)

    with pytest.raises(HTTPException) as exc_info:
        await ai_filter_service.enqueue_ai_filter(db_session, video_id)
    assert exc_info.value.status_code == 409


async def test_enqueue_ai_filter_short_circuits_when_already_in_flight(
    db_session, monkeypatch, tmp_path
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    await processing_job_repository.create(db_session, video_id=video_id, job_type=ProcessingJobType.FILTER)

    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue a duplicate job")),
    )

    await ai_filter_service.enqueue_ai_filter(db_session, video_id)

    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    assert len(result.scalars().all()) == 1  # no second job created


@pytest.mark.parametrize("in_flight_status", [ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING])
async def test_enqueue_ai_filter_reclaims_stale_job_from_crashed_worker(
    db_session, monkeypatch, tmp_path, in_flight_status
):
    """A FILTER job whose `updated_at` hasn't moved in longer than
    stale_job_threshold_seconds is treated as abandoned (its worker most
    likely crashed) rather than genuinely in flight -- reclaimed (FAILED)
    so a fresh job can be enqueued instead of blocking every future retry
    forever."""
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    stale_job = await processing_job_repository.create(
        db_session, video_id=video_id, job_type=ProcessingJobType.FILTER
    )
    stale_job.status = in_flight_status
    threshold = get_settings().stale_job_threshold_seconds
    stale_job.updated_at = datetime.now(timezone.utc) - timedelta(seconds=threshold + 1)
    await db_session.commit()

    calls = []
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: calls.append((name, kwargs)))

    await ai_filter_service.enqueue_ai_filter(db_session, video_id)

    assert len(calls) == 1
    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id).order_by(ProcessingJob.created_at)
    )
    jobs = result.scalars().all()
    assert len(jobs) == 2
    assert jobs[0].id == stale_job.id
    assert jobs[0].status == ProcessingJobStatus.FAILED
    assert "crashed" in jobs[0].error_message
    assert jobs[1].status == ProcessingJobStatus.PENDING


async def test_enqueue_ai_filter_does_not_reclaim_job_within_threshold(db_session, monkeypatch, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    recent_job = await processing_job_repository.create(
        db_session, video_id=video_id, job_type=ProcessingJobType.FILTER
    )
    recent_job.status = ProcessingJobStatus.RUNNING
    await db_session.commit()

    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue a duplicate job")),
    )

    await ai_filter_service.enqueue_ai_filter(db_session, video_id)

    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    assert len(result.scalars().all()) == 1


async def test_enqueue_ai_filter_integrity_error_race_returns_existing_video_not_500(
    db_session, monkeypatch, tmp_path
):
    """Same deterministic race-simulation approach as
    test_ingestion.py::test_enqueue_ingestion_integrity_error_race_returns_existing_job_not_500:
    `create()` is monkeypatched so its one call both performs a real
    insert (standing in for a concurrent request winning the race) and
    then raises IntegrityError (standing in for our own insert losing it
    to the new partial unique index on processing_jobs). Proves
    enqueue_ai_filter rolls back, re-queries, and returns cleanly instead
    of letting the IntegrityError become an unhandled 500."""
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    real_create = processing_job_repository.create

    async def _create_then_lose_the_race(db, *, video_id, job_type):
        await real_create(db, video_id=video_id, job_type=job_type)
        raise IntegrityError("duplicate active filter job for video", None, None)

    monkeypatch.setattr(processing_job_repository, "create", _create_then_lose_the_race)
    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue after losing the race")),
    )

    video = await ai_filter_service.enqueue_ai_filter(db_session, video_id)

    assert video.id == video_id
    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    assert len(result.scalars().all()) == 1


async def test_enqueue_ai_filter_unknown_video_raises_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await ai_filter_service.enqueue_ai_filter(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_enqueue_ai_filter_broker_failure_marks_job_failed(db_session, monkeypatch, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)

    def _raise(*args, **kwargs):
        raise ConnectionError("broker unreachable")

    monkeypatch.setattr(celery_app, "send_task", _raise)

    with pytest.raises(HTTPException) as exc_info:
        await ai_filter_service.enqueue_ai_filter(db_session, video_id)
    assert exc_info.value.status_code == 503

    job = await _job_for(db_session, video_id)
    assert job.status == ProcessingJobStatus.FAILED
    assert job.error_message is not None


# --- execute_ai_filter ---------------------------------------------------


async def _make_job(db_session, video_id: uuid.UUID) -> ProcessingJob:
    return await processing_job_repository.create(
        db_session, video_id=video_id, job_type=ProcessingJobType.FILTER
    )


async def test_execute_ai_filter_success_approved(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    result = await ai_filter_service.execute_ai_filter(
        db_session, video_id, job.id, provider=FakeAIProvider(result=_approved_result())
    )

    assert result.status == VideoStatus.AI_APPROVED
    assert result.latest_ai_evaluation is not None
    assert result.latest_ai_evaluation.decision == AIDecision.APPROVED
    assert result.latest_ai_evaluation.confidence == 0.9
    assert result.latest_ai_evaluation.provider == "fake"

    completed_job = await _job_for(db_session, video_id)
    assert completed_job.status == ProcessingJobStatus.COMPLETED
    assert completed_job.completed_at is not None


async def test_execute_ai_filter_low_confidence_forces_review_required(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    result = await ai_filter_service.execute_ai_filter(
        db_session, video_id, job.id, provider=FakeAIProvider(result=_approved_result(confidence=0.2))
    )

    assert result.status == VideoStatus.AI_REVIEW_REQUIRED
    assert result.latest_ai_evaluation.decision == AIDecision.REVIEW_REQUIRED


async def test_execute_ai_filter_provider_error_marks_video_ai_failed(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    with pytest.raises(HTTPException) as exc_info:
        await ai_filter_service.execute_ai_filter(
            db_session,
            video_id,
            job.id,
            provider=FakeAIProvider(error=AIProviderUnavailableError("rate limited")),
        )
    assert exc_info.value.status_code == 503

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.AI_FAILED
    assert video.latest_ai_evaluation is not None
    assert video.latest_ai_evaluation.decision == AIDecision.FAILED

    failed_job = await _job_for(db_session, video_id)
    assert failed_job.status == ProcessingJobStatus.FAILED


async def test_execute_ai_filter_data_error_maps_to_502(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    with pytest.raises(HTTPException) as exc_info:
        await ai_filter_service.execute_ai_filter(
            db_session,
            video_id,
            job.id,
            provider=FakeAIProvider(error=AIProviderDataError("malformed")),
        )
    assert exc_info.value.status_code == 502


async def test_execute_ai_filter_no_local_file_marks_video_ai_failed(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path, local_path=None)
    job = await _make_job(db_session, video_id)

    with pytest.raises(HTTPException) as exc_info:
        await ai_filter_service.execute_ai_filter(
            db_session, video_id, job.id, provider=FakeAIProvider(result=_approved_result())
        )
    assert exc_info.value.status_code == 502

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.AI_FAILED


async def test_execute_ai_filter_unexpected_error_marks_job_and_video_failed_not_stuck_running(
    db_session, tmp_path
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    with pytest.raises(RuntimeError, match="boom"):
        await ai_filter_service.execute_ai_filter(
            db_session, video_id, job.id, provider=_UnexpectedlyBrokenAIProvider()
        )

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.AI_FAILED

    failed_job = await _job_for(db_session, video_id)
    assert failed_job.status == ProcessingJobStatus.FAILED
    assert "boom" in failed_job.error_message


async def test_execute_ai_filter_original_exception_survives_if_mark_failed_also_fails(
    db_session, tmp_path, monkeypatch
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    async def _mark_failed_also_raises(db, job, error_message):
        raise RuntimeError("mark_failed itself failed")

    monkeypatch.setattr(processing_job_repository, "mark_failed", _mark_failed_also_raises)

    with pytest.raises(RuntimeError, match="boom"):
        await ai_filter_service.execute_ai_filter(
            db_session, video_id, job.id, provider=_UnexpectedlyBrokenAIProvider()
        )


async def test_execute_ai_filter_unknown_video_raises_value_error(db_session):
    with pytest.raises(ValueError):
        await ai_filter_service.execute_ai_filter(db_session, uuid.uuid4(), uuid.uuid4())


async def test_execute_ai_filter_unknown_job_raises_value_error(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)

    with pytest.raises(ValueError):
        await ai_filter_service.execute_ai_filter(db_session, video_id, uuid.uuid4())
