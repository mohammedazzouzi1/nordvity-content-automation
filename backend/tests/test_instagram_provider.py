"""Tests for InstagramProvider: mapping raw Business Discovery data into
DiscoveredVideo/SourceMetadata domain objects, and video eligibility rules.

Uses a real InstagramProvider with a real InstagramClient, but the client's
HTTP transport is mocked (httpx.MockTransport) — no real network access.
"""
import httpx
import pytest

from app.models.enums import Platform
from app.providers.social.base import (
    ProviderAccountIneligibleError,
    ProviderNotImplementedError,
)
from app.providers.social.instagram import InstagramProvider
from app.providers.social.instagram_client import InstagramClient
from app.services.url_normalization import InvalidSourceURLError


class _FakeSource:
    def __init__(self, external_id: str | None = "acmehandle"):
        self.external_id = external_id


def _provider(handler) -> InstagramProvider:
    client = InstagramClient(
        access_token="tok",
        business_account_id="biz-123",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    return InstagramProvider(client=client)


def _media_response(items: list[dict]) -> httpx.Response:
    return httpx.Response(
        200, json={"business_discovery": {"media": {"data": items, "paging": {}}}}
    )


def test_provider_platform_is_instagram():
    provider = InstagramProvider()
    assert provider.platform == Platform.INSTAGRAM


def test_validate_source_still_works_unchanged():
    provider = InstagramProvider()
    result = provider.validate_source("https://instagram.com/acmehandle")
    assert result.normalized_url == "https://www.instagram.com/acmehandle/"
    with pytest.raises(InvalidSourceURLError):
        provider.validate_source("not-a-url")


async def test_discover_videos_returns_only_video_media():
    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response(
            [
                {"id": "1", "media_type": "VIDEO", "permalink": "https://ig/p/1/", "caption": "hi"},
                {"id": "2", "media_type": "IMAGE", "permalink": "https://ig/p/2/"},
                {"id": "3", "media_type": "CAROUSEL_ALBUM", "permalink": "https://ig/p/3/"},
                {"id": "4", "media_type": "VIDEO", "permalink": "https://ig/p/4/"},
            ]
        )

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert {v.external_id for v in videos} == {"1", "4"}


async def test_discover_videos_empty_media_returns_empty_list():
    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response([])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert videos == []


async def test_discover_videos_missing_caption_and_timestamp():
    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response([{"id": "1", "media_type": "VIDEO", "permalink": "https://ig/p/1/"}])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert len(videos) == 1
    assert videos[0].caption is None
    assert videos[0].published_at is None


async def test_discover_videos_parses_timestamp():
    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response(
            [
                {
                    "id": "1",
                    "media_type": "VIDEO",
                    "permalink": "https://ig/p/1/",
                    "timestamp": "2026-03-05T10:30:00+0000",
                }
            ]
        )

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert videos[0].published_at is not None
    assert videos[0].published_at.year == 2026


async def test_discover_videos_malformed_timestamp_is_none_not_fatal():
    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response(
            [{"id": "1", "media_type": "VIDEO", "permalink": "https://ig/p/1/", "timestamp": "not-a-date"}]
        )

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert len(videos) == 1
    assert videos[0].published_at is None


async def test_discover_videos_missing_id_surfaces_as_incomplete_item():
    """A VIDEO item missing its id is not fabricated — it's returned with an
    empty external_id so ingestion_service's own validity check counts it
    as failed, rather than being silently dropped or invented."""

    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response([{"media_type": "VIDEO", "permalink": "https://ig/p/1/"}])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert len(videos) == 1
    assert videos[0].external_id == ""


async def test_discover_videos_missing_permalink_surfaces_as_incomplete_item():
    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response([{"id": "1", "media_type": "VIDEO"}])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert len(videos) == 1
    assert videos[0].source_url == ""


async def test_discover_videos_account_ineligible_propagates():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    with pytest.raises(ProviderAccountIneligibleError):
        await _provider(handler).discover_videos(_FakeSource())


async def test_fetch_source_metadata_maps_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "business_discovery": {
                    "username": "acmehandle",
                    "biography": "We make things",
                    "followers_count": 500,
                }
            },
        )

    metadata = await _provider(handler).fetch_source_metadata(_FakeSource())
    assert metadata.external_id == "acmehandle"
    assert metadata.display_name == "We make things"


async def test_fetch_source_metadata_ineligible_account():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    with pytest.raises(ProviderAccountIneligibleError):
        await _provider(handler).fetch_source_metadata(_FakeSource())


async def test_fetch_video_metadata_not_implemented():
    provider = InstagramProvider()
    with pytest.raises(ProviderNotImplementedError):
        await provider.fetch_video_metadata(_FakeSource(), external_id="123")


async def test_discover_videos_without_username_raises_data_error():
    from app.providers.social.base import ProviderDataError

    provider = InstagramProvider()
    with pytest.raises(ProviderDataError):
        await provider.discover_videos(_FakeSource(external_id=None))
