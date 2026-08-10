"""Tests for the low-level Instagram profile-scraping HTTP client.

All network access is mocked via httpx.MockTransport — no test in this file
(or anywhere in the normal suite) depends on Instagram being online, and no
test relies on any authentication/anti-bot bypass mechanism (there is none
to test: this client never logs in, stores cookies, rotates proxies, or
solves challenges — it fails cleanly instead).
"""
import json

import httpx
import pytest

from app.providers.social.base import (
    ProviderAccountIneligibleError,
    ProviderDataError,
    ProviderUnavailableError,
)
from app.providers.social.instagram_scraping_client import InstagramScrapingClient


def _profile_html(
    username: str,
    media_nodes: list[dict],
    *,
    is_private: bool = False,
    biography: str | None = "We make things",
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


def _client(handler) -> InstagramScrapingClient:
    return InstagramScrapingClient(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def _video_node(node_id: str, shortcode: str, **extra) -> dict:
    return {"id": node_id, "__typename": "GraphVideo", "shortcode": shortcode, **extra}


def _image_node(node_id: str, shortcode: str) -> dict:
    return {"id": node_id, "__typename": "GraphImage", "shortcode": shortcode}


async def test_get_media_returns_video_and_image_items_with_normalized_media_type():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=_profile_html(
                "acmehandle", [_video_node("1", "abc"), _image_node("2", "xyz")]
            ),
        )

    items = await _client(handler).get_media("acmehandle")
    assert len(items) == 2
    assert items[0]["media_type"] == "VIDEO"
    assert items[0]["permalink"] == "https://www.instagram.com/p/abc/"
    assert items[1]["media_type"] == "IMAGE"


async def test_get_media_maps_carousel_to_carousel_album():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=_profile_html("acmehandle", [{"id": "3", "__typename": "GraphSidecar", "shortcode": "car"}]),
        )

    items = await _client(handler).get_media("acmehandle")
    assert items[0]["media_type"] == "CAROUSEL_ALBUM"


async def test_get_media_empty_profile_returns_empty_list():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_profile_html("acmehandle", []))

    items = await _client(handler).get_media("acmehandle")
    assert items == []


async def test_get_media_parses_caption_and_timestamp():
    def handler(request: httpx.Request) -> httpx.Response:
        node = _video_node(
            "1",
            "abc",
            taken_at_timestamp=1700000000,
            edge_media_to_caption={"edges": [{"node": {"text": "hello world"}}]},
        )
        return httpx.Response(200, text=_profile_html("acmehandle", [node]))

    items = await _client(handler).get_media("acmehandle")
    assert items[0]["caption"] == "hello world"
    assert items[0]["timestamp"] is not None
    assert items[0]["timestamp"].startswith("2023-")


async def test_get_media_missing_shortcode_yields_empty_permalink_not_fabricated():
    def handler(request: httpx.Request) -> httpx.Response:
        node = {"id": "1", "__typename": "GraphVideo"}
        return httpx.Response(200, text=_profile_html("acmehandle", [node]))

    items = await _client(handler).get_media("acmehandle")
    assert items[0]["permalink"] == ""


async def test_get_media_missing_id_yields_empty_id_not_fabricated():
    def handler(request: httpx.Request) -> httpx.Response:
        node = {"__typename": "GraphVideo", "shortcode": "abc"}
        return httpx.Response(200, text=_profile_html("acmehandle", [node]))

    items = await _client(handler).get_media("acmehandle")
    assert items[0]["id"] == ""


async def test_private_account_raises_ineligible_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_profile_html("acmehandle", [], is_private=True))

    with pytest.raises(ProviderAccountIneligibleError):
        await _client(handler).get_media("acmehandle")


async def test_get_account_returns_profile_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_profile_html("acmehandle", [], biography="We make things"))

    account = await _client(handler).get_account("acmehandle")
    assert account["username"] == "acmehandle"
    assert account["biography"] == "We make things"


async def test_missing_shared_data_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><body>nothing here</body></html>")

    with pytest.raises(ProviderDataError):
        await _client(handler).get_media("acmehandle")


async def test_malformed_shared_data_json_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text="<html><script>window._sharedData = {not valid json};</script></html>"
        )

    with pytest.raises(ProviderDataError):
        await _client(handler).get_media("acmehandle")


async def test_unexpected_shared_data_shape_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text="<html><script>window._sharedData = {\"entry_data\": {}};</script></html>"
        )

    with pytest.raises(ProviderDataError):
        await _client(handler).get_media("acmehandle")


def test_login_wall_redirect_raises_unavailable_error():
    """When Instagram's final response URL is its login page (the outcome
    of a real login-wall redirect, which httpx.AsyncClient follows before
    this check runs), the client fails cleanly rather than doing anything
    to get past it."""
    response = httpx.Response(
        200,
        text="<html>login</html>",
        request=httpx.Request("GET", "https://www.instagram.com/accounts/login/"),
    )
    with pytest.raises(ProviderUnavailableError):
        InstagramScrapingClient._check_not_login_wall(response)


async def test_not_found_profile_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="not found")

    with pytest.raises(ProviderDataError):
        await _client(handler).get_media("nosuchaccount")


async def test_rate_limited_raises_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="rate limited")

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


async def test_upstream_5xx_raises_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


async def test_network_failure_raises_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


async def test_timeout_raises_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out", request=request)

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_media("acmehandle")


def test_invalid_username_rejected_before_request():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("should not send a request for an invalid username")

    import asyncio

    with pytest.raises(ProviderDataError):
        asyncio.run(_client(handler).get_media("not a valid username!"))


async def test_scraper_sends_no_authentication_headers_or_cookies():
    """Guards the product constraint that scraping never uses login
    sessions, stolen cookies, or auth tokens — only a plain public GET."""
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        return httpx.Response(200, text=_profile_html("acmehandle", []))

    await _client(handler).get_media("acmehandle")

    headers = captured["headers"]
    assert "cookie" not in headers
    assert "authorization" not in headers


# --- get_video_download_url ------------------------------------------------


def _post_html(*, video_url: str | None) -> str:
    shortcode_media: dict = {"is_video": video_url is not None}
    if video_url is not None:
        shortcode_media["video_url"] = video_url
    shared_data = {
        "entry_data": {"PostPage": [{"graphql": {"shortcode_media": shortcode_media}}]}
    }
    return f"<html><body><script>window._sharedData = {json.dumps(shared_data)};</script></body></html>"


_PERMALINK = "https://www.instagram.com/p/abc123/"


async def test_get_video_download_url_returns_video_url():
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == _PERMALINK
        return httpx.Response(
            200, text=_post_html(video_url="https://cdn.example.com/video.mp4")
        )

    url = await _client(handler).get_video_download_url(_PERMALINK)
    assert url == "https://cdn.example.com/video.mp4"


async def test_get_video_download_url_non_video_post_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_post_html(video_url=None))

    with pytest.raises(ProviderDataError):
        await _client(handler).get_video_download_url(_PERMALINK)


async def test_get_video_download_url_rejects_invalid_permalink_before_request():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("should not send a request for an invalid permalink")

    with pytest.raises(ProviderDataError):
        await _client(handler).get_video_download_url("https://evil.example.com/not-instagram")


async def test_get_video_download_url_missing_post_data_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><body>nothing here</body></html>")

    with pytest.raises(ProviderDataError):
        await _client(handler).get_video_download_url(_PERMALINK)


async def test_get_video_download_url_network_failure_raises_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ProviderUnavailableError):
        await _client(handler).get_video_download_url(_PERMALINK)
