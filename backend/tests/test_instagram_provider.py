"""Tests for InstagramProvider: mapping raw scraped Instagram data into
DiscoveredVideo/SourceMetadata domain objects, and video eligibility rules.

Uses a real InstagramProvider with a real InstagramScrapingClient (the
current default discovery client), but the client's HTTP transport is
mocked (httpx.MockTransport) — no test in this file accesses real
Instagram.
"""
import json

import httpx
import pytest

from app.models.enums import Platform
from app.providers.social.base import (
    ProviderAccountIneligibleError,
    ProviderNotImplementedError,
)
from app.providers.social.instagram import InstagramProvider
from app.providers.social.instagram_client import InstagramClient
from app.providers.social.instagram_scraping_client import InstagramScrapingClient
from app.services.url_normalization import InvalidSourceURLError


class _FakeSource:
    def __init__(self, external_id: str | None = "acmehandle"):
        self.external_id = external_id


def _provider(handler) -> InstagramProvider:
    client = InstagramScrapingClient(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    return InstagramProvider(client=client)


def _profile_html(
    username: str,
    media_nodes: list[dict],
    *,
    is_private: bool = False,
    biography: str | None = None,
) -> str:
    shared_data = {
        "entry_data": {
            "ProfilePage": [
                {
                    "graphql": {
                        "user": {
                            "username": username,
                            "biography": biography,
                            "is_private": is_private,
                            "edge_owner_to_timeline_media": {
                                "edges": [{"node": node} for node in media_nodes]
                            },
                        }
                    }
                }
            ]
        }
    }
    return f"<html><body><script>window._sharedData = {json.dumps(shared_data)};</script></body></html>"


def _profile_response(media_nodes: list[dict], **kwargs) -> httpx.Response:
    return httpx.Response(200, text=_profile_html("acmehandle", media_nodes, **kwargs))


def test_provider_platform_is_instagram():
    provider = InstagramProvider()
    assert provider.platform == Platform.INSTAGRAM


def test_default_client_is_scraping_client_not_api_client():
    """Regression guard for the product decision: discovery must default to
    scraping, never the (still-retained) Business Discovery API client."""
    provider = InstagramProvider()
    assert isinstance(provider._client(), InstagramScrapingClient)


def test_api_client_remains_available_for_future_injection():
    """The Business Discovery API client is kept isolated and usable, just
    not wired in as the default — future milestones can still opt into it
    without touching InstagramProvider's discovery logic."""
    api_client = InstagramClient(access_token="tok", business_account_id="biz-123")
    provider = InstagramProvider(client=api_client)
    assert provider._client() is api_client


def test_validate_source_still_works_unchanged():
    provider = InstagramProvider()
    result = provider.validate_source("https://instagram.com/acmehandle")
    assert result.normalized_url == "https://www.instagram.com/acmehandle/"
    with pytest.raises(InvalidSourceURLError):
        provider.validate_source("not-a-url")


async def test_discover_videos_returns_only_video_media():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response(
            [
                {"id": "1", "__typename": "GraphVideo", "shortcode": "p1"},
                {"id": "2", "__typename": "GraphImage", "shortcode": "p2"},
                {"id": "3", "__typename": "GraphSidecar", "shortcode": "p3"},
                {"id": "4", "__typename": "GraphVideo", "shortcode": "p4"},
            ]
        )

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert {v.external_id for v in videos} == {"1", "4"}


async def test_discover_videos_empty_profile_returns_empty_list():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response([])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert videos == []


async def test_discover_videos_missing_caption_and_timestamp():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response([{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert len(videos) == 1
    assert videos[0].caption is None
    assert videos[0].published_at is None


async def test_discover_videos_parses_timestamp():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response(
            [
                {
                    "id": "1",
                    "__typename": "GraphVideo",
                    "shortcode": "p1",
                    "taken_at_timestamp": 1772700600,
                }
            ]
        )

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert videos[0].published_at is not None
    assert videos[0].published_at.year == 2026


async def test_discover_videos_missing_id_surfaces_as_incomplete_item():
    """A VIDEO item missing its id is not fabricated — it's returned with an
    empty external_id so ingestion_service's own validity check counts it
    as failed, rather than being silently dropped or invented."""

    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response([{"__typename": "GraphVideo", "shortcode": "p1"}])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert len(videos) == 1
    assert videos[0].external_id == ""


async def test_discover_videos_missing_shortcode_surfaces_as_incomplete_item():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response([{"id": "1", "__typename": "GraphVideo"}])

    videos = await _provider(handler).discover_videos(_FakeSource())
    assert len(videos) == 1
    assert videos[0].source_url == ""


async def test_discover_videos_private_account_raises_ineligible():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response([], is_private=True)

    with pytest.raises(ProviderAccountIneligibleError):
        await _provider(handler).discover_videos(_FakeSource())


async def test_fetch_source_metadata_maps_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response([], biography="We make things")

    metadata = await _provider(handler).fetch_source_metadata(_FakeSource())
    assert metadata.external_id == "acmehandle"
    assert metadata.display_name == "We make things"


async def test_fetch_source_metadata_private_account_ineligible():
    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response([], is_private=True)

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


async def test_get_video_download_url_delegates_to_scraping_client():
    permalink = "https://www.instagram.com/p/abc123/"

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == permalink
        shared_data = {
            "entry_data": {
                "PostPage": [
                    {
                        "graphql": {
                            "shortcode_media": {
                                "is_video": True,
                                "video_url": "https://cdn.example.com/video.mp4",
                            }
                        }
                    }
                ]
            }
        }
        return httpx.Response(200, text=f"<script>window._sharedData = {json.dumps(shared_data)};</script>")

    url = await _provider(handler).get_video_download_url(
        _FakeSource(), external_id="123", source_url=permalink
    )
    assert url == "https://cdn.example.com/video.mp4"


async def test_get_video_download_url_not_implemented_for_api_client():
    """Regression guard: switching InstagramProvider to the retained API
    client must not silently pretend to support download-URL resolution —
    that path is deliberately untouched by this milestone."""
    api_client = InstagramClient(access_token="tok", business_account_id="biz-123")
    provider = InstagramProvider(client=api_client)
    with pytest.raises(ProviderNotImplementedError):
        await provider.get_video_download_url(
            _FakeSource(), external_id="123", source_url="https://ig/p/abc/"
        )
