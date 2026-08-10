"""Tests for the low-level Instagram Business Discovery HTTP client.

This client is retained for a future API-based discovery milestone but is
*not* used by the current (scraping-based) default discovery path — see
instagram_scraping_client.py / test_instagram_scraping_client.py for that.

All network access is mocked via httpx.MockTransport — no test in this
file (or anywhere in the normal suite) depends on Instagram being online.
"""
import asyncio

import httpx
import pytest

from app.providers.social.base import (
    ProviderAccountIneligibleError,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderDataError,
    ProviderUnavailableError,
)
from app.providers.social.instagram_client import InstagramClient


def _client(handler) -> InstagramClient:
    return InstagramClient(
        access_token="test-token",
        business_account_id="biz-123",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def test_missing_access_token_raises_configuration_error():
    with pytest.raises(ProviderConfigurationError):
        InstagramClient(access_token=None, business_account_id="biz-123")


def test_missing_business_account_id_raises_configuration_error():
    with pytest.raises(ProviderConfigurationError):
        InstagramClient(access_token="tok", business_account_id=None)


def test_valid_configuration_constructs_client():
    client = InstagramClient(access_token="tok", business_account_id="biz-123")
    assert client is not None


async def test_get_media_returns_items():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "business_discovery": {
                    "media": {
                        "data": [{"id": "1", "media_type": "VIDEO", "permalink": "https://a/1"}],
                        "paging": {},
                    }
                }
            },
        )

    items = await _client(handler).get_media("acmehandle")
    assert len(items) == 1
    assert items[0]["id"] == "1"


async def test_get_media_empty_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"business_discovery": {"media": {"data": [], "paging": {}}}}
        )

    items = await _client(handler).get_media("acmehandle")
    assert items == []


async def test_get_media_paginates_up_to_max_pages():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if "cursor" not in str(request.url):
            return httpx.Response(
                200,
                json={
                    "business_discovery": {
                        "media": {
                            "data": [{"id": "1", "media_type": "VIDEO", "permalink": "https://a/1"}],
                            "paging": {"next": "https://graph.facebook.com/next?cursor=2"},
                        }
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [{"id": "2", "media_type": "VIDEO", "permalink": "https://a/2"}],
                "paging": {},
            },
        )

    items = await _client(handler).get_media("acmehandle", page_size=10, max_pages=3)
    assert [item["id"] for item in items] == ["1", "2"]
    assert calls["count"] == 2


async def test_get_media_stops_at_max_pages_without_infinite_loop():
    """Instagram keeps returning a `next` cursor on every page; the client
    must still stop cleanly at `max_pages` rather than looping forever."""
    calls = {"count": 0}
    always_next_page = {
        "data": [{"id": "x", "media_type": "VIDEO", "permalink": "https://a/x"}],
        "paging": {"next": "https://graph.facebook.com/next?cursor=always"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(200, json={"business_discovery": {"media": always_next_page}})
        return httpx.Response(200, json=always_next_page)

    items = await _client(handler).get_media("acmehandle", max_pages=2)
    assert calls["count"] == 2
    assert len(items) == 2


async def test_account_not_discoverable_raises_ineligible_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    with pytest.raises(ProviderAccountIneligibleError):
        await _client(handler).get_media("personalaccount")


async def test_authentication_error_code_190():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "Invalid OAuth token", "code": 190}})

    with pytest.raises(ProviderAuthenticationError):
        await _client(handler).get_media("acmehandle")


async def test_permission_error_code_10():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "Permission denied", "code": 10}})

    with pytest.raises(ProviderAuthenticationError):
        await _client(handler).get_media("acmehandle")


@pytest.mark.parametrize("code", [4, 17, 32, 613])
async def test_rate_limit_errors_map_to_unavailable(code):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "Rate limited", "code": code}})

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


async def test_upstream_5xx_maps_to_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"message": "Service unavailable"}})

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


async def test_malformed_json_maps_to_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json")

    with pytest.raises(ProviderDataError):
        await _client(handler).get_media("acmehandle")


async def test_unexpected_4xx_maps_to_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"not": "an error envelope"})

    with pytest.raises(ProviderDataError):
        await _client(handler).get_media("acmehandle")


async def test_network_failure_maps_to_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


async def test_timeout_maps_to_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out", request=request)

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


async def test_get_account_returns_profile_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "business_discovery": {
                    "username": "acmehandle",
                    "followers_count": 1000,
                    "media_count": 42,
                }
            },
        )

    account = await _client(handler).get_account("acmehandle")
    assert account["username"] == "acmehandle"
    assert account["followers_count"] == 1000


def test_invalid_username_rejected_before_request():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("should not send a request for an invalid username")

    with pytest.raises(ProviderDataError):
        asyncio.run(_client(handler).get_media("not a valid username!"))
