"""Tests for download_service, split across its two halves:

- enqueue_download: the fast synchronous half (job creation, video status,
  handing off to Celery via `celery_app.send_task`, mocked here -- no real
  broker, matching this codebase's convention of never depending on live
  infra in tests).
- execute_download: the actual fetch/store work (real InstagramProvider,
  mocked HTTP via httpx.MockTransport, real repositories/DB), verifying
  Video/ProcessingJob state transitions and that the downloaded file
  actually lands on disk under pytest's tmp_path.
"""
import hashlib
import json
import uuid
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.enums import Platform, ProcessingJobStatus, ProcessingJobType, VideoStatus
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.source import Source
from app.providers.social.instagram import InstagramProvider
from app.providers.social.instagram_scraping_client import InstagramScrapingClient
from app.repositories import processing_job_repository, video_repository
from app.services import download_service
from app.workers.celery_app import celery_app

PERMALINK = "https://www.instagram.com/p/abc123/"
CDN_URL = "https://cdn.example.com/video.mp4"
VIDEO_BYTES = b"fake video file bytes"

NON_TERMINAL_STATUSES_WITH_FILE = [VideoStatus.DOWNLOADED, VideoStatus.ACCEPTED, VideoStatus.REJECTED]
IN_FLIGHT_STATUSES = [VideoStatus.QUEUED, VideoStatus.DOWNLOADING]


async def _make_source(db_session) -> Source:
    partner = Partner(name="Download Test Partner")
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


async def _make_video(db_session, source: Source, **post_hoc) -> uuid.UUID:
    video = await video_repository.create(
        db_session,
        source_id=source.id,
        external_id="1",
        source_url=PERMALINK,
    )
    if post_hoc:
        for key, value in post_hoc.items():
            setattr(video, key, value)
        await db_session.commit()
        await db_session.refresh(video)
    return video.id


def _post_page_response(*, video_url: str | None) -> httpx.Response:
    shortcode_media: dict = {"is_video": video_url is not None}
    if video_url is not None:
        shortcode_media["video_url"] = video_url
    shared_data = {"entry_data": {"PostPage": [{"graphql": {"shortcode_media": shortcode_media}}]}}
    return httpx.Response(
        200, text=f"<script>window._sharedData = {json.dumps(shared_data)};</script>"
    )


def _provider(handler) -> InstagramProvider:
    client = InstagramScrapingClient(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    return InstagramProvider(client=client)


async def _job_for(db_session, video_id: uuid.UUID) -> ProcessingJob:
    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    return result.scalar_one()


# --- enqueue_download -------------------------------------------------


async def test_enqueue_download_creates_job_and_queues_video(db_session, monkeypatch):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source)

    calls = []
    monkeypatch.setattr(
        celery_app, "send_task", lambda name, kwargs: calls.append((name, kwargs))
    )

    video = await download_service.enqueue_download(db_session, video_id)

    assert video.status == VideoStatus.QUEUED
    job = await _job_for(db_session, video_id)
    assert job.job_type == ProcessingJobType.DOWNLOAD
    assert job.status == ProcessingJobStatus.PENDING
    assert calls == [("app.workers.download_video", {"video_id": str(video_id), "job_id": str(job.id)})]


@pytest.mark.parametrize("initial_status", NON_TERMINAL_STATUSES_WITH_FILE)
async def test_enqueue_download_short_circuits_when_file_already_exists(
    db_session, monkeypatch, tmp_path, initial_status
):
    source = await _make_source(db_session)
    video_id = await _make_video(
        db_session,
        source,
        status=initial_status,
        local_path=str(tmp_path / "already-there.mp4"),
        checksum="deadbeef",
        file_size_bytes=123,
    )

    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue")),
    )

    video = await download_service.enqueue_download(db_session, video_id)

    assert video.status == initial_status
    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.parametrize("initial_status", IN_FLIGHT_STATUSES)
async def test_enqueue_download_short_circuits_when_already_in_flight(
    db_session, monkeypatch, initial_status
):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, status=initial_status)

    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue a duplicate job")),
    )

    video = await download_service.enqueue_download(db_session, video_id)

    assert video.status == initial_status
    result = await db_session.execute(
        select(ProcessingJob).where(ProcessingJob.video_id == video_id)
    )
    assert result.scalar_one_or_none() is None


async def test_enqueue_download_unknown_video_raises_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await download_service.enqueue_download(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_enqueue_download_broker_failure_marks_job_and_video_failed(db_session, monkeypatch):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source)

    def _raise(*args, **kwargs):
        raise ConnectionError("broker unreachable")

    monkeypatch.setattr(celery_app, "send_task", _raise)

    with pytest.raises(HTTPException) as exc_info:
        await download_service.enqueue_download(db_session, video_id)
    assert exc_info.value.status_code == 503

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.FAILED

    job = await _job_for(db_session, video_id)
    assert job.status == ProcessingJobStatus.FAILED
    assert job.error_message is not None


# --- execute_download ---------------------------------------------------


async def _make_job(db_session, video_id: uuid.UUID) -> ProcessingJob:
    return await processing_job_repository.create(
        db_session, video_id=video_id, job_type=ProcessingJobType.DOWNLOAD
    )


async def test_execute_download_success_stores_file_and_updates_video(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source)
    job = await _make_job(db_session, video_id)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == PERMALINK:
            return _post_page_response(video_url=CDN_URL)
        if str(request.url) == CDN_URL:
            return httpx.Response(200, content=VIDEO_BYTES, headers={"content-type": "video/mp4"})
        raise AssertionError(f"unexpected request to {request.url}")

    result = await download_service.execute_download(
        db_session,
        video_id,
        job.id,
        provider=_provider(handler),
        storage_root=tmp_path,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    assert result.status == VideoStatus.DOWNLOADED
    assert result.local_path is not None
    assert result.local_path.endswith(f"{video_id}.mp4")
    stored = Path(result.local_path)
    assert stored.exists()
    assert stored.read_bytes() == VIDEO_BYTES
    assert result.checksum == hashlib.sha256(VIDEO_BYTES).hexdigest()
    assert result.file_size_bytes == len(VIDEO_BYTES)

    completed_job = await _job_for(db_session, video_id)
    assert completed_job.job_type == ProcessingJobType.DOWNLOAD
    assert completed_job.status == ProcessingJobStatus.COMPLETED
    assert completed_job.completed_at is not None


async def test_execute_download_url_resolution_failure_marks_video_failed(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source)
    job = await _make_job(db_session, video_id)

    def handler(request: httpx.Request) -> httpx.Response:
        return _post_page_response(video_url=None)  # not a video post

    with pytest.raises(HTTPException) as exc_info:
        await download_service.execute_download(
            db_session,
            video_id,
            job.id,
            provider=_provider(handler),
            storage_root=tmp_path,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
    assert exc_info.value.status_code == 502

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.FAILED

    failed_job = await _job_for(db_session, video_id)
    assert failed_job.status == ProcessingJobStatus.FAILED
    assert failed_job.error_message is not None


async def test_execute_download_byte_fetch_network_failure_marks_video_failed(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source)
    job = await _make_job(db_session, video_id)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == PERMALINK:
            return _post_page_response(video_url=CDN_URL)
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(HTTPException) as exc_info:
        await download_service.execute_download(
            db_session,
            video_id,
            job.id,
            provider=_provider(handler),
            storage_root=tmp_path,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
    assert exc_info.value.status_code == 503

    video = await video_repository.get_by_id(db_session, video_id)
    assert video.status == VideoStatus.FAILED


async def test_execute_download_unknown_video_raises_value_error(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source)
    job = await _make_job(db_session, video_id)

    with pytest.raises(ValueError):
        await download_service.execute_download(
            db_session, uuid.uuid4(), job.id, storage_root=tmp_path
        )


async def test_execute_download_unknown_job_raises_value_error(db_session, tmp_path):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source)

    with pytest.raises(ValueError):
        await download_service.execute_download(
            db_session, video_id, uuid.uuid4(), storage_root=tmp_path
        )
