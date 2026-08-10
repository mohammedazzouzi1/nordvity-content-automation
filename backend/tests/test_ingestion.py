"""Tests for the ingestion service: discovery orchestration, deduplication,
and error handling.

Orchestration is exercised with an in-test fake provider (not shipped in
application code) injected via `ingestion_service.ingest_source(...,
provider=...)`. The wiring to the real, registered providers is covered
separately: TikTok/Facebook still have no real integration (see
`test_real_provider_not_implemented_returns_501`); Instagram now does
(see test_instagram_ingestion.py).
"""
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.models.enums import Platform
from app.models.partner import Partner
from app.models.source import Source
from app.providers.social.base import (
    DiscoveredVideo,
    ProviderDataError,
    ProviderNotImplementedError,
    ProviderUnavailableError,
    SocialProvider,
)
from app.services import ingestion_service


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


async def test_successful_discovery_creates_videos(db_session):
    source = await _make_source(db_session)
    provider = FakeProvider(
        videos=[
            DiscoveredVideo(external_id="v1", source_url="https://a/1"),
            DiscoveredVideo(external_id="v2", source_url="https://a/2"),
        ]
    )

    summary = await ingestion_service.ingest_source(db_session, source.id, provider=provider)

    assert summary.discovered == 2
    assert summary.created == 2
    assert summary.duplicates == 0
    assert summary.failed == 0


async def test_empty_discovery(db_session):
    source = await _make_source(db_session)
    provider = FakeProvider(videos=[])

    summary = await ingestion_service.ingest_source(db_session, source.id, provider=provider)

    assert summary.discovered == 0
    assert summary.created == 0
    assert summary.duplicates == 0
    assert summary.failed == 0


async def test_malformed_provider_result_counts_as_failed(db_session):
    source = await _make_source(db_session)
    provider = FakeProvider(
        videos=[
            DiscoveredVideo(external_id="", source_url="https://a/1"),
            DiscoveredVideo(external_id="v2", source_url=""),
            DiscoveredVideo(external_id="v3", source_url="https://a/3"),
        ]
    )

    summary = await ingestion_service.ingest_source(db_session, source.id, provider=provider)

    assert summary.discovered == 3
    assert summary.created == 1
    assert summary.failed == 2


async def test_second_discovery_does_not_duplicate(db_session):
    source = await _make_source(db_session)
    videos = [DiscoveredVideo(external_id="v1", source_url="https://a/1")]

    first = await ingestion_service.ingest_source(
        db_session, source.id, provider=FakeProvider(videos=videos)
    )
    second = await ingestion_service.ingest_source(
        db_session, source.id, provider=FakeProvider(videos=videos)
    )

    assert first.created == 1
    assert first.duplicates == 0
    assert second.created == 0
    assert second.duplicates == 1


async def test_discovered_metadata_is_persisted(db_session):
    source = await _make_source(db_session)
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

    await ingestion_service.ingest_source(db_session, source.id, provider=provider)

    from app.repositories import video_repository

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
    provider = FakeProvider(error=error)

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.ingest_source(db_session, source.id, provider=provider)

    assert exc_info.value.status_code == expected_status


async def test_ingest_unknown_source_returns_404(db_session):
    import uuid

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.ingest_source(db_session, uuid.uuid4())

    assert exc_info.value.status_code == 404


async def test_ingest_inactive_source_returns_409(db_session):
    source = await _make_source(db_session)
    source.is_active = False
    await db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.ingest_source(
            db_session, source.id, provider=FakeProvider(videos=[])
        )

    assert exc_info.value.status_code == 409


async def test_real_provider_not_implemented_returns_501(db_session):
    """Exercises the actual registry-wired path (no fake provider), for a
    platform with no real integration yet. Instagram now has a real
    integration (see test_instagram_ingestion.py) so this uses TikTok."""
    source = await _make_source(db_session, platform=Platform.TIKTOK)

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.ingest_source(db_session, source.id)

    assert exc_info.value.status_code == 501
