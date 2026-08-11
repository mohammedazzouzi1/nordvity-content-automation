"""Tests for transform_service, split across its two halves:

- enqueue_transform: the fast synchronous half (job creation, handing off
  to Celery via `celery_app.send_task`, mocked here -- no real broker).
- execute_transform: the actual ffmpeg normalization work, against a real,
  tiny ffmpeg-generated video under tmp_path (same posture as
  test_transform.py -- skipped if ffmpeg/ffprobe aren't available).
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
from app.models.enums import Platform, ProcessingJobStatus, ProcessingJobType, VideoStatus
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.source import Source
from app.repositories import processing_job_repository, video_repository
from app.services import transform_service
from app.workers.celery_app import celery_app

FFMPEG = os.environ.get("FFMPEG_BINARY_PATH") or shutil.which("ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BINARY_PATH") or shutil.which("ffprobe")

pytestmark = pytest.mark.skipif(
    not FFMPEG or not FFPROBE, reason="ffmpeg/ffprobe not available on this host"
)

NON_TRANSFORMABLE_STATUSES = [
    VideoStatus.DISCOVERED,
    VideoStatus.QUEUED,
    VideoStatus.DOWNLOADING,
    VideoStatus.DOWNLOADED,
    VideoStatus.AI_APPROVED,
    VideoStatus.AI_REJECTED,
    VideoStatus.AI_REVIEW_REQUIRED,
    VideoStatus.AI_FAILED,
    VideoStatus.REJECTED,
    VideoStatus.PROCESSING,
]
TRANSFORMABLE_STATUSES = [VideoStatus.ACCEPTED, VideoStatus.PROCESSED, VideoStatus.FAILED]


async def _make_source(db_session) -> Source:
    partner = Partner(name="Transform Test Partner")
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
            "-i", "testsrc=duration=1:size=64x64:rate=10",
            "-pix_fmt", "yuv420p",
            "-y",
            str(video_path),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )
    return str(video_path)


async def _make_video(
    db_session, source: Source, tmp_path: Path, *, status=VideoStatus.ACCEPTED, local_path: str | None = "SET", **post_hoc
) -> uuid.UUID:
    video = await video_repository.create(
        db_session,
        source_id=source.id,
        external_id="1",
        source_url="https://www.instagram.com/p/abc123/",
    )
    video.status = status
    video.local_path = _make_test_video_file(tmp_path) if local_path == "SET" else local_path
    for key, value in post_hoc.items():
        setattr(video, key, value)
    await db_session.commit()
    await db_session.refresh(video)
    return video.id


async def _job_for(db_session, video_id: uuid.UUID) -> ProcessingJob:
    result = await db_session.execute(
        select(ProcessingJob).where(
            ProcessingJob.video_id == video_id, ProcessingJob.job_type == ProcessingJobType.TRANSFORM
        )
    )
    return result.scalar_one()


# --- enqueue_transform ----------------------------------------------------


async def test_enqueue_transform_creates_job(db_session, monkeypatch, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)

    calls = []
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: calls.append((name, kwargs)))

    video = await transform_service.enqueue_transform(db_session, video_id)

    assert video.status == VideoStatus.ACCEPTED  # enqueue itself doesn't change status
    job = await _job_for(db_session, video_id)
    assert job.status == ProcessingJobStatus.PENDING
    assert calls == [("app.workers.transform_video", {"video_id": str(video_id), "job_id": str(job.id)})]


@pytest.mark.parametrize("initial_status", NON_TRANSFORMABLE_STATUSES)
async def test_enqueue_transform_rejects_non_transformable_status(db_session, tmp_path, initial_status):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path, status=initial_status)

    with pytest.raises(HTTPException) as exc_info:
        await transform_service.enqueue_transform(db_session, video_id)
    assert exc_info.value.status_code == 409


@pytest.mark.parametrize("initial_status", TRANSFORMABLE_STATUSES)
async def test_enqueue_transform_allowed_from_every_transformable_status(
    db_session, monkeypatch, tmp_path, initial_status
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path, status=initial_status)
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: None)

    video = await transform_service.enqueue_transform(db_session, video_id)
    assert video.status == initial_status


async def test_enqueue_transform_unknown_video_raises_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await transform_service.enqueue_transform(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_enqueue_transform_short_circuits_when_already_in_flight(db_session, monkeypatch, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    await processing_job_repository.create(db_session, video_id=video_id, job_type=ProcessingJobType.TRANSFORM)

    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue a duplicate job")),
    )

    await transform_service.enqueue_transform(db_session, video_id)

    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    assert len(result.scalars().all()) == 1


async def test_enqueue_transform_reclaims_stale_job_from_crashed_worker(db_session, monkeypatch, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    stale_job = await processing_job_repository.create(
        db_session, video_id=video_id, job_type=ProcessingJobType.TRANSFORM
    )
    stale_job.status = ProcessingJobStatus.RUNNING
    threshold = get_settings().stale_job_threshold_seconds
    stale_job.updated_at = datetime.now(timezone.utc) - timedelta(seconds=threshold + 1)
    await db_session.commit()

    calls = []
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: calls.append((name, kwargs)))

    await transform_service.enqueue_transform(db_session, video_id)

    assert len(calls) == 1
    await db_session.refresh(stale_job)
    assert stale_job.status == ProcessingJobStatus.FAILED


async def test_enqueue_transform_integrity_error_race_returns_existing_video_not_500(
    db_session, monkeypatch, tmp_path
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    real_create = processing_job_repository.create

    async def _create_then_lose_the_race(db, *, video_id, job_type):
        await real_create(db, video_id=video_id, job_type=job_type)
        raise IntegrityError("duplicate active transform job for video", None, None)

    monkeypatch.setattr(processing_job_repository, "create", _create_then_lose_the_race)
    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue after losing the race")),
    )

    video = await transform_service.enqueue_transform(db_session, video_id)

    assert video.id == video_id
    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    assert len(result.scalars().all()) == 1


async def test_enqueue_transform_broker_failure_marks_job_failed(db_session, monkeypatch, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)

    def _raise(*args, **kwargs):
        raise ConnectionError("broker unreachable")

    monkeypatch.setattr(celery_app, "send_task", _raise)

    with pytest.raises(HTTPException) as exc_info:
        await transform_service.enqueue_transform(db_session, video_id)
    assert exc_info.value.status_code == 503

    job = await _job_for(db_session, video_id)
    assert job.status == ProcessingJobStatus.FAILED


# --- execute_transform -----------------------------------------------------


async def _make_job(db_session, video_id: uuid.UUID) -> ProcessingJob:
    return await processing_job_repository.create(
        db_session, video_id=video_id, job_type=ProcessingJobType.TRANSFORM
    )


async def test_execute_transform_success(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    result = await transform_service.execute_transform(db_session, video_id, job.id)

    assert result.status == VideoStatus.PROCESSED
    assert result.transformed_path is not None
    assert Path(result.transformed_path).exists()
    assert result.transformed_checksum is not None
    assert result.transformed_file_size_bytes > 0
    # Original download must survive untouched.
    assert result.local_path is not None
    assert Path(result.local_path).exists()

    completed_job = await _job_for(db_session, video_id)
    assert completed_job.status == ProcessingJobStatus.COMPLETED


async def test_execute_transform_no_local_file_marks_video_failed(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path, local_path=None)
    job = await _make_job(db_session, video_id)

    with pytest.raises(HTTPException) as exc_info:
        await transform_service.execute_transform(db_session, video_id, job.id)
    assert exc_info.value.status_code == 502

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.FAILED

    failed_job = await _job_for(db_session, video_id)
    assert failed_job.status == ProcessingJobStatus.FAILED
    assert failed_job.error_message is not None


async def test_execute_transform_corrupt_source_marks_video_failed(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path, local_path=None)
    bogus_path = tmp_path / "bogus.mp4"
    bogus_path.write_bytes(b"not a real video")
    video = await video_repository.get_by_id(db_session, video_id)
    video.local_path = str(bogus_path)
    await db_session.commit()

    job = await _make_job(db_session, video_id)

    with pytest.raises(HTTPException) as exc_info:
        await transform_service.execute_transform(db_session, video_id, job.id)
    assert exc_info.value.status_code == 502

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.FAILED


async def test_execute_transform_unexpected_error_marks_job_and_video_failed(db_session, tmp_path, monkeypatch):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    def _raise(*args, **kwargs):
        raise RuntimeError("boom")

    import app.services.transform_service as transform_service_module
    monkeypatch.setattr(transform_service_module, "transform_video", _raise)

    with pytest.raises(RuntimeError, match="boom"):
        await transform_service.execute_transform(db_session, video_id, job.id)

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.FAILED

    failed_job = await _job_for(db_session, video_id)
    assert failed_job.status == ProcessingJobStatus.FAILED
    assert "boom" in failed_job.error_message


async def test_execute_transform_original_exception_survives_if_mark_failed_also_fails(
    db_session, tmp_path, monkeypatch
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)
    job = await _make_job(db_session, video_id)

    def _raise(*args, **kwargs):
        raise RuntimeError("boom")

    import app.services.transform_service as transform_service_module
    monkeypatch.setattr(transform_service_module, "transform_video", _raise)

    async def _mark_failed_also_raises(db, job, error_message):
        raise RuntimeError("mark_failed itself failed")

    monkeypatch.setattr(processing_job_repository, "mark_failed", _mark_failed_also_raises)

    with pytest.raises(RuntimeError, match="boom"):
        await transform_service.execute_transform(db_session, video_id, job.id)


async def test_execute_transform_unknown_video_raises_value_error(db_session):
    with pytest.raises(ValueError):
        await transform_service.execute_transform(db_session, uuid.uuid4(), uuid.uuid4())


async def test_execute_transform_unknown_job_raises_value_error(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, tmp_path)

    with pytest.raises(ValueError):
        await transform_service.execute_transform(db_session, video_id, uuid.uuid4())
