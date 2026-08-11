"""Tests for the ingestion service, split across its two halves:

- enqueue_ingestion: the fast synchronous half (job creation, handing off
  to Celery via `celery_app.send_task`, mocked here -- no real broker,
  matching this codebase's convention of never depending on live infra in
  tests), plus the in-flight duplicate-run guard.
- execute_ingestion: the actual discovery/dedup/persist orchestration.
  Exercised with an in-test fake provider (not shipped in application
  code) injected via `ingestion_service.execute_ingestion(...,
  provider=...)`. The wiring to the real, registered providers is covered
  separately: TikTok/Facebook still have no real integration (see
  `test_real_provider_not_implemented_returns_501`); Instagram now does
  (see test_instagram_ingestion.py).
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.models.enums import Platform, ProcessingJobStatus
from app.models.ingestion_job import IngestionJob
from app.models.partner import Partner
from app.models.source import Source
from app.providers.social.base import (
    DiscoveredVideo,
    ProviderDataError,
    ProviderNotImplementedError,
    ProviderUnavailableError,
    SocialProvider,
)
from app.repositories import ingestion_job_repository, video_repository
from app.services import ingestion_service
from app.workers.celery_app import celery_app


class FakeProvider(SocialProvider):
    platform = Platform.INSTAGRAM

    def __init__(self, videos=None, error=None):
        self._videos = videos or []
        self._error = error

    async def fetch_source_metadata(self, source):
        raise ProviderNotImplementedError("not used in these tests")

    async def discover_videos(self, source):
        if self._error is not None:
            raise self._error
        return self._videos

    async def fetch_video_metadata(self, source, external_id):
        raise ProviderNotImplementedError("not used in these tests")

    async def get_video_download_url(self, source, external_id, source_url):
        raise ProviderNotImplementedError("not used in these tests")


async def _make_source(db_session, platform: Platform = Platform.INSTAGRAM) -> Source:
    partner = Partner(name="Ingestion Test Partner")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=platform,
        profile_url="https://www.instagram.com/acmehandle/",
        is_active=True,
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)
    return source


async def _make_job(db_session, source_id) -> IngestionJob:
    return await ingestion_job_repository.create(db_session, source_id=source_id)


# --- execute_ingestion ---------------------------------------------------


async def test_successful_discovery_creates_videos(db_session):
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    provider = FakeProvider(
        videos=[
            DiscoveredVideo(external_id="v1", source_url="https://a/1"),
            DiscoveredVideo(external_id="v2", source_url="https://a/2"),
        ]
    )

    summary = await ingestion_service.execute_ingestion(
        db_session, source.id, job.id, provider=provider
    )

    assert summary.discovered == 2
    assert summary.created == 2
    assert summary.duplicates == 0
    assert summary.failed == 0

    completed_job = await ingestion_job_repository.get_by_id(db_session, job.id)
    assert completed_job.discovered_count == 2
    assert completed_job.created_count == 2
    assert completed_job.duplicate_count == 0
    assert completed_job.failed_count == 0


async def test_empty_discovery(db_session):
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    provider = FakeProvider(videos=[])

    summary = await ingestion_service.execute_ingestion(
        db_session, source.id, job.id, provider=provider
    )

    assert summary.discovered == 0
    assert summary.created == 0
    assert summary.duplicates == 0
    assert summary.failed == 0


async def test_malformed_provider_result_counts_as_failed(db_session):
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    provider = FakeProvider(
        videos=[
            DiscoveredVideo(external_id="", source_url="https://a/1"),
            DiscoveredVideo(external_id="v2", source_url=""),
            DiscoveredVideo(external_id="v3", source_url="https://a/3"),
        ]
    )

    summary = await ingestion_service.execute_ingestion(
        db_session, source.id, job.id, provider=provider
    )

    assert summary.discovered == 3
    assert summary.created == 1
    assert summary.failed == 2


async def test_second_discovery_does_not_duplicate(db_session):
    source = await _make_source(db_session)
    videos = [DiscoveredVideo(external_id="v1", source_url="https://a/1")]

    job1 = await _make_job(db_session, source.id)
    first = await ingestion_service.execute_ingestion(
        db_session, source.id, job1.id, provider=FakeProvider(videos=videos)
    )
    job2 = await _make_job(db_session, source.id)
    second = await ingestion_service.execute_ingestion(
        db_session, source.id, job2.id, provider=FakeProvider(videos=videos)
    )

    assert first.created == 1
    assert first.duplicates == 0
    assert second.created == 0
    assert second.duplicates == 1


async def test_execute_ingestion_integrity_error_mid_loop_does_not_break_later_iterations(
    db_session, monkeypatch
):
    """A concurrent-duplicate IntegrityError partway through the dedup
    loop calls `db.rollback()`, which expires every ORM object in the
    session -- including `source`. Every read after that point (the rest
    of the loop, and the post-loop IngestionSummary construction) must use
    the `source_id` parameter, not `source.id`, or this would crash with
    MissingGreenlet. `video_repository.create` is monkeypatched so its
    first call raises IntegrityError (standing in for a concurrently
    created duplicate video) and its second call succeeds for real --
    deterministically driving both the "next loop iteration" and
    "after the loop" post-rollback read paths without needing true
    concurrency."""
    source = await _make_source(db_session)
    source_id = source.id  # captured before execute_ingestion's own rollback expires `source`
    job = await _make_job(db_session, source_id)
    job_id = job.id
    provider = FakeProvider(
        videos=[
            DiscoveredVideo(external_id="v1", source_url="https://a/1"),
            DiscoveredVideo(external_id="v2", source_url="https://a/2"),
        ]
    )

    real_create = video_repository.create
    calls = 0

    async def _first_call_loses_the_race(db, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise IntegrityError("duplicate video for source", None, None)
        return await real_create(db, **kwargs)

    monkeypatch.setattr(video_repository, "create", _first_call_loses_the_race)

    summary = await ingestion_service.execute_ingestion(
        db_session, source_id, job_id, provider=provider
    )

    assert summary.discovered == 2
    assert summary.duplicates == 1
    assert summary.created == 1

    # The second video must have actually been persisted -- proving the
    # loop's second iteration (reading source_id after the first
    # iteration's rollback) ran to completion rather than crashing.
    video2 = await video_repository.get_by_source_and_external_id(db_session, source_id, "v2")
    assert video2 is not None

    completed_job = await ingestion_job_repository.get_by_id(db_session, job_id)
    assert completed_job.status == ProcessingJobStatus.COMPLETED
    assert completed_job.created_count == 1
    assert completed_job.duplicate_count == 1


async def test_discovered_metadata_is_persisted(db_session):
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    published = datetime(2026, 1, 1, tzinfo=timezone.utc)
    provider = FakeProvider(
        videos=[
            DiscoveredVideo(
                external_id="v1",
                source_url="https://a/1",
                caption="hello world",
                published_at=published,
            )
        ]
    )

    await ingestion_service.execute_ingestion(db_session, source.id, job.id, provider=provider)

    video = await video_repository.get_by_source_and_external_id(db_session, source.id, "v1")
    assert video is not None
    assert video.caption == "hello world"
    assert video.published_at == published


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (ProviderNotImplementedError("nope"), 501),
        (ProviderUnavailableError("down"), 503),
        (ProviderDataError("bad data"), 502),
    ],
)
async def test_provider_errors_map_to_controlled_http_errors(
    db_session, error, expected_status
):
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    provider = FakeProvider(error=error)

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.execute_ingestion(db_session, source.id, job.id, provider=provider)

    assert exc_info.value.status_code == expected_status

    failed_job = await ingestion_job_repository.get_by_id(db_session, job.id)
    assert failed_job.status == ProcessingJobStatus.FAILED
    assert failed_job.error_message is not None


async def test_execute_ingestion_unexpected_error_marks_job_failed_not_stuck_running(db_session):
    """A plain RuntimeError (not a ProviderError, not an HTTPException) is
    not something `_discover`'s error ladder maps -- it must still be
    caught by the outer catch-all so the job ends up FAILED instead of
    stuck RUNNING forever with no error_message."""
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    provider = FakeProvider(error=RuntimeError("boom"))

    with pytest.raises(RuntimeError, match="boom"):
        await ingestion_service.execute_ingestion(db_session, source.id, job.id, provider=provider)

    failed_job = await ingestion_job_repository.get_by_id(db_session, job.id)
    assert failed_job.status == ProcessingJobStatus.FAILED
    assert failed_job.status != ProcessingJobStatus.RUNNING
    assert failed_job.error_message is not None
    assert "boom" in failed_job.error_message


async def test_execute_ingestion_original_exception_survives_if_mark_failed_also_fails(
    db_session, monkeypatch
):
    """If the catch-all's own attempt to record the failure (mark_failed)
    itself raises -- e.g. the DB connection is the actual problem -- the
    ORIGINAL exception must still be what propagates, not the secondary
    one, or the real cause would be replaced by a misleading one."""
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    provider = FakeProvider(error=RuntimeError("original boom"))

    async def _mark_failed_also_raises(db, job, error_message):
        raise RuntimeError("mark_failed itself failed")

    monkeypatch.setattr(ingestion_job_repository, "mark_failed", _mark_failed_also_raises)

    with pytest.raises(RuntimeError, match="original boom"):
        await ingestion_service.execute_ingestion(db_session, source.id, job.id, provider=provider)


async def test_execute_ingestion_unknown_source_raises_value_error(db_session):
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)

    with pytest.raises(ValueError):
        await ingestion_service.execute_ingestion(db_session, uuid.uuid4(), job.id)


async def test_execute_ingestion_unknown_job_raises_value_error(db_session):
    source = await _make_source(db_session)

    with pytest.raises(ValueError):
        await ingestion_service.execute_ingestion(db_session, source.id, uuid.uuid4())


async def test_execute_ingestion_source_deactivated_mid_flight_fails_job(db_session):
    source = await _make_source(db_session)
    job = await _make_job(db_session, source.id)
    source.is_active = False
    await db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.execute_ingestion(
            db_session, source.id, job.id, provider=FakeProvider(videos=[])
        )
    assert exc_info.value.status_code == 409

    failed_job = await ingestion_job_repository.get_by_id(db_session, job.id)
    assert failed_job.status == ProcessingJobStatus.FAILED
    assert failed_job.error_message == "Source is not active"


async def test_real_provider_not_implemented_returns_501(db_session):
    """Exercises the actual registry-wired path (no fake provider), for a
    platform with no real integration yet. Instagram now has a real
    integration (see test_instagram_ingestion.py) so this uses TikTok."""
    source = await _make_source(db_session, platform=Platform.TIKTOK)
    job = await _make_job(db_session, source.id)

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.execute_ingestion(db_session, source.id, job.id)

    assert exc_info.value.status_code == 501


# --- enqueue_ingestion -----------------------------------------------------


async def test_enqueue_ingestion_creates_pending_job_and_enqueues(db_session, monkeypatch):
    source = await _make_source(db_session)

    calls = []
    monkeypatch.setattr(
        celery_app, "send_task", lambda name, kwargs: calls.append((name, kwargs))
    )

    job = await ingestion_service.enqueue_ingestion(db_session, source.id)

    assert job.status == ProcessingJobStatus.PENDING
    assert job.source_id == source.id
    assert calls == [("app.workers.ingest_source", {"source_id": str(source.id), "job_id": str(job.id)})]


async def test_enqueue_ingestion_unknown_source_raises_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.enqueue_ingestion(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_enqueue_ingestion_inactive_source_raises_409(db_session):
    source = await _make_source(db_session)
    source.is_active = False
    await db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.enqueue_ingestion(db_session, source.id)
    assert exc_info.value.status_code == 409


@pytest.mark.parametrize("in_flight_status", ["pending", "running"])
async def test_enqueue_ingestion_short_circuits_when_already_in_flight(
    db_session, monkeypatch, in_flight_status
):
    source = await _make_source(db_session)
    existing_job = await ingestion_job_repository.create(db_session, source_id=source.id)
    existing_job.status = ProcessingJobStatus(in_flight_status)
    await db_session.commit()

    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue a duplicate job")),
    )

    job = await ingestion_service.enqueue_ingestion(db_session, source.id)

    assert job.id == existing_job.id


@pytest.mark.parametrize("in_flight_status", ["pending", "running"])
async def test_enqueue_ingestion_reclaims_stale_job_from_crashed_worker(
    db_session, monkeypatch, in_flight_status
):
    """A job whose `updated_at` hasn't moved in longer than
    stale_job_threshold_seconds is treated as abandoned (its worker most
    likely crashed) rather than genuinely in flight -- reclaimed (FAILED)
    so a fresh job can be enqueued instead of blocking every future retry
    forever."""
    source = await _make_source(db_session)
    stale_job = await ingestion_job_repository.create(db_session, source_id=source.id)
    stale_job.status = ProcessingJobStatus(in_flight_status)
    threshold = get_settings().stale_job_threshold_seconds
    stale_job.updated_at = datetime.now(timezone.utc) - timedelta(seconds=threshold + 1)
    await db_session.commit()

    calls = []
    monkeypatch.setattr(
        celery_app, "send_task", lambda name, kwargs: calls.append((name, kwargs))
    )

    job = await ingestion_service.enqueue_ingestion(db_session, source.id)

    assert job.id != stale_job.id
    assert job.status == ProcessingJobStatus.PENDING
    assert len(calls) == 1

    await db_session.refresh(stale_job)
    assert stale_job.status == ProcessingJobStatus.FAILED
    assert stale_job.error_message is not None
    assert "crashed" in stale_job.error_message


async def test_enqueue_ingestion_does_not_reclaim_job_within_threshold(db_session, monkeypatch):
    """A job that's merely slow (still within the staleness threshold)
    must still be treated as genuinely in flight -- the reclaim path must
    not fire prematurely and duplicate real, in-progress work."""
    source = await _make_source(db_session)
    recent_job = await ingestion_job_repository.create(db_session, source_id=source.id)
    recent_job.status = ProcessingJobStatus.RUNNING
    await db_session.commit()

    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue a duplicate job")),
    )

    job = await ingestion_service.enqueue_ingestion(db_session, source.id)

    assert job.id == recent_job.id
    assert job.status == ProcessingJobStatus.RUNNING


async def test_enqueue_ingestion_broker_failure_marks_job_failed(db_session, monkeypatch):
    source = await _make_source(db_session)

    def _raise(*args, **kwargs):
        raise ConnectionError("broker unreachable")

    monkeypatch.setattr(celery_app, "send_task", _raise)

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.enqueue_ingestion(db_session, source.id)
    assert exc_info.value.status_code == 503

    active_job = await ingestion_job_repository.get_active_for_source(db_session, source.id)
    assert active_job is None  # it's FAILED now, not active

    result = await db_session.execute(
        select(IngestionJob).where(IngestionJob.source_id == source.id)
    )
    job = result.scalar_one()
    assert job.status == ProcessingJobStatus.FAILED
    assert job.error_message is not None


async def test_enqueue_ingestion_broker_failure_still_raises_503_if_mark_failed_also_fails(
    db_session, monkeypatch
):
    """If the attempt to record the broker failure (mark_failed) itself
    raises, the caller must still get the intended, clean 503 -- not a
    secondary, unhandled exception from mark_failed replacing it."""
    source = await _make_source(db_session)

    def _raise(*args, **kwargs):
        raise ConnectionError("broker unreachable")

    monkeypatch.setattr(celery_app, "send_task", _raise)

    async def _mark_failed_also_raises(db, job, error_message):
        raise RuntimeError("mark_failed itself failed")

    monkeypatch.setattr(ingestion_job_repository, "mark_failed", _mark_failed_also_raises)

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.enqueue_ingestion(db_session, source.id)
    assert exc_info.value.status_code == 503


async def test_enqueue_ingestion_integrity_error_race_returns_existing_job_not_500(
    db_session, monkeypatch
):
    """Reproducing true concurrent transactions isn't reliable in this
    test architecture (single connection per test, no established pattern
    for driving two literally-simultaneous DB sessions against the same
    test database). Instead this deterministically drives the exact code
    path a real race would hit: `create()` is monkeypatched so its one
    call both performs a real insert (standing in for a concurrent
    request that wins the race) and then raises IntegrityError (standing
    in for our own insert losing it to the partial unique index) --
    proving `enqueue_ingestion` rolls back, re-queries, and returns the
    concurrent job instead of letting the IntegrityError become an
    unhandled 500. The partial unique index itself is verified separately
    and deterministically at the DB level in test_database.py.
    """
    source = await _make_source(db_session)
    source_id = source.id  # captured before the handler's own rollback expires `source`
    real_create = ingestion_job_repository.create

    async def _create_then_lose_the_race(db, *, source_id):
        concurrent_job = await real_create(db, source_id=source_id)
        raise IntegrityError("duplicate active ingestion job for source", None, None)

    monkeypatch.setattr(ingestion_job_repository, "create", _create_then_lose_the_race)
    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not enqueue after losing the race")),
    )

    job = await ingestion_service.enqueue_ingestion(db_session, source_id)

    assert job.status == ProcessingJobStatus.PENDING
    assert job.source_id == source_id
