"""Tests for video_service: listing/filtering and accept/reject review
decisions, against the real DB (db_session), no HTTP/provider involved.

Mirrors test_download_service.py's directness: real repositories/DB, videos
seeded directly via video_repository + post-hoc attribute overrides instead
of running a full discovery/download flow.
"""
import uuid

import pytest
from fastapi import HTTPException

from app.models.enums import Platform, VideoStatus
from app.models.partner import Partner
from app.models.source import Source
from app.repositories import video_repository
from app.services import video_service

NON_REVIEWABLE_STATUSES = [
    VideoStatus.DISCOVERED,
    VideoStatus.QUEUED,
    VideoStatus.DOWNLOADING,
    VideoStatus.PROCESSING,
    VideoStatus.PROCESSED,
    VideoStatus.FAILED,
]


async def _make_source(db_session, *, external_id: str = "acmehandle") -> Source:
    partner = Partner(name="Video Service Test Partner")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=Platform.INSTAGRAM,
        profile_url=f"https://www.instagram.com/{external_id}/",
        external_id=external_id,
        is_active=True,
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)
    return source


async def _make_video(db_session, source: Source, *, external_id: str, **post_hoc) -> uuid.UUID:
    video = await video_repository.create(
        db_session,
        source_id=source.id,
        external_id=external_id,
        source_url=f"https://www.instagram.com/p/{external_id}/",
    )
    if post_hoc:
        for key, value in post_hoc.items():
            setattr(video, key, value)
        await db_session.commit()
        await db_session.refresh(video)
    return video.id


async def test_list_videos_returns_all_when_no_filters(db_session):
    source = await _make_source(db_session)
    await _make_video(db_session, source, external_id="1")
    await _make_video(db_session, source, external_id="2")

    results = await video_service.list_videos(db_session)

    assert len(results) == 2


async def test_list_videos_filters_by_status(db_session):
    source = await _make_source(db_session)
    await _make_video(db_session, source, external_id="1", status=VideoStatus.DOWNLOADED)
    await _make_video(db_session, source, external_id="2", status=VideoStatus.DISCOVERED)

    results = await video_service.list_videos(db_session, status=VideoStatus.DOWNLOADED)

    assert [v.external_id for v in results] == ["1"]


async def test_list_videos_filters_by_source_id(db_session):
    source_a = await _make_source(db_session, external_id="a")
    source_b = await _make_source(db_session, external_id="b")
    await _make_video(db_session, source_a, external_id="1")
    await _make_video(db_session, source_b, external_id="2")

    results = await video_service.list_videos(db_session, source_id=source_a.id)

    assert [v.external_id for v in results] == ["1"]


async def test_list_videos_respects_limit_and_offset(db_session):
    source = await _make_source(db_session)
    await _make_video(db_session, source, external_id="1")
    await _make_video(db_session, source, external_id="2")
    await _make_video(db_session, source, external_id="3")

    first_page = await video_service.list_videos(db_session, limit=2, offset=0)
    second_page = await video_service.list_videos(db_session, limit=2, offset=2)

    assert [v.external_id for v in first_page] == ["1", "2"]
    assert [v.external_id for v in second_page] == ["3"]


async def test_list_videos_empty_result(db_session):
    results = await video_service.list_videos(db_session)
    assert results == []


async def test_get_video_or_404_found(db_session):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, external_id="1")

    video = await video_service.get_video_or_404(db_session, video_id)

    assert video.id == video_id


async def test_get_video_or_404_unknown_raises(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await video_service.get_video_or_404(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_accept_video_from_downloaded(db_session):
    source = await _make_source(db_session)
    video_id = await _make_video(
        db_session, source, external_id="1", status=VideoStatus.DOWNLOADED
    )

    video = await video_service.accept_video(db_session, video_id)

    assert video.status == VideoStatus.ACCEPTED


async def test_accept_video_idempotent_when_already_accepted(db_session):
    source = await _make_source(db_session)
    video_id = await _make_video(
        db_session, source, external_id="1", status=VideoStatus.ACCEPTED
    )

    video = await video_service.accept_video(db_session, video_id)

    assert video.status == VideoStatus.ACCEPTED


async def test_accept_video_reverses_a_rejected_decision(db_session):
    source = await _make_source(db_session)
    video_id = await _make_video(
        db_session, source, external_id="1", status=VideoStatus.REJECTED
    )

    video = await video_service.accept_video(db_session, video_id)

    assert video.status == VideoStatus.ACCEPTED


async def test_accept_video_unknown_id_raises_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await video_service.accept_video(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


@pytest.mark.parametrize("initial_status", NON_REVIEWABLE_STATUSES)
async def test_accept_video_raises_409_for_non_reviewable_status(db_session, initial_status):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, external_id="1", status=initial_status)

    with pytest.raises(HTTPException) as exc_info:
        await video_service.accept_video(db_session, video_id)
    assert exc_info.value.status_code == 409


async def test_reject_video_from_downloaded(db_session):
    source = await _make_source(db_session)
    video_id = await _make_video(
        db_session, source, external_id="1", status=VideoStatus.DOWNLOADED
    )

    video = await video_service.reject_video(db_session, video_id)

    assert video.status == VideoStatus.REJECTED


async def test_reject_video_idempotent_when_already_rejected(db_session):
    source = await _make_source(db_session)
    video_id = await _make_video(
        db_session, source, external_id="1", status=VideoStatus.REJECTED
    )

    video = await video_service.reject_video(db_session, video_id)

    assert video.status == VideoStatus.REJECTED


async def test_reject_video_reverses_an_accepted_decision(db_session):
    source = await _make_source(db_session)
    video_id = await _make_video(
        db_session, source, external_id="1", status=VideoStatus.ACCEPTED
    )

    video = await video_service.reject_video(db_session, video_id)

    assert video.status == VideoStatus.REJECTED


async def test_reject_video_unknown_id_raises_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await video_service.reject_video(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


@pytest.mark.parametrize("initial_status", NON_REVIEWABLE_STATUSES)
async def test_reject_video_raises_409_for_non_reviewable_status(db_session, initial_status):
    source = await _make_source(db_session)
    video_id = await _make_video(db_session, source, external_id="1", status=initial_status)

    with pytest.raises(HTTPException) as exc_info:
        await video_service.reject_video(db_session, video_id)
    assert exc_info.value.status_code == 409
