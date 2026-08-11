"""Tests for app/providers/destinations/.

get_authorization_url is the one method implemented for real (pure URL
construction, no network call) -- fully tested here. Every other method
is still DestinationProviderNotImplementedError pending verification
against real platform credentials this environment doesn't have (see each
provider module's own STATUS docstring); this suite proves that boundary
is honest (raises the typed error, not a fabricated success) rather than
exercising real network behavior.
"""
from urllib.parse import parse_qs, urlsplit

import pytest

from app.core.config import get_settings
from app.models.enums import Platform
from app.providers.destinations.base import (
    DestinationProviderConfigurationError,
    DestinationProviderNotImplementedError,
    UnsupportedDestinationPlatformError,
)
from app.providers.destinations.facebook import FacebookDestinationProvider
from app.providers.destinations.instagram import InstagramDestinationProvider
from app.providers.destinations.registry import get_destination_provider
from app.providers.destinations.tiktok import TikTokDestinationProvider


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    yield
    get_settings.cache_clear()


def test_registry_returns_expected_provider_per_platform():
    assert isinstance(get_destination_provider(Platform.INSTAGRAM), InstagramDestinationProvider)
    assert isinstance(get_destination_provider(Platform.FACEBOOK), FacebookDestinationProvider)
    assert isinstance(get_destination_provider(Platform.TIKTOK), TikTokDestinationProvider)


def test_registry_unknown_platform_raises(monkeypatch):
    import app.providers.destinations.registry as registry_module

    monkeypatch.setitem(registry_module._PROVIDERS, Platform.INSTAGRAM, None)
    del registry_module._PROVIDERS[Platform.INSTAGRAM]
    with pytest.raises(UnsupportedDestinationPlatformError):
        get_destination_provider(Platform.INSTAGRAM)


class TestInstagramAuthorizationUrl:
    def test_builds_expected_url(self, monkeypatch):
        monkeypatch.setenv("META_APP_ID", "123456")
        get_settings.cache_clear()

        provider = InstagramDestinationProvider()
        url = provider.get_authorization_url(
            state="abc123", redirect_uri="https://app.example.com/oauth/instagram/callback"
        )

        parsed = urlsplit(url)
        assert parsed.scheme == "https"
        assert parsed.netloc == "www.facebook.com"
        assert "/dialog/oauth" in parsed.path

        query = parse_qs(parsed.query)
        assert query["client_id"] == ["123456"]
        assert query["state"] == ["abc123"]
        assert query["redirect_uri"] == ["https://app.example.com/oauth/instagram/callback"]
        assert query["response_type"] == ["code"]
        scopes = query["scope"][0].split(",")
        assert "instagram_basic" in scopes
        assert "instagram_content_publish" in scopes
        assert "pages_show_list" in scopes
        assert "pages_read_engagement" in scopes

    def test_missing_app_id_raises_configuration_error(self, monkeypatch):
        monkeypatch.delenv("META_APP_ID", raising=False)
        get_settings.cache_clear()

        provider = InstagramDestinationProvider()
        with pytest.raises(DestinationProviderConfigurationError, match="META_APP_ID"):
            provider.get_authorization_url(state="abc", redirect_uri="https://example.com/cb")

    @pytest.mark.parametrize(
        "method_name",
        ["exchange_code", "refresh_token", "get_account", "validate_connection", "publish_video", "get_publication_status"],
    )
    async def test_unimplemented_methods_raise_typed_error(self, monkeypatch, method_name):
        monkeypatch.setenv("META_APP_ID", "123456")
        get_settings.cache_clear()
        provider = InstagramDestinationProvider()
        method = getattr(provider, method_name)

        kwargs_by_method = {
            "exchange_code": {"code": "c", "redirect_uri": "https://example.com/cb"},
            "refresh_token": {"refresh_token": "r"},
            "get_account": {"access_token": "t"},
            "validate_connection": {"access_token": "t"},
            "publish_video": {"access_token": "t", "video_url": "https://example.com/v.mp4", "caption": None},
            "get_publication_status": {"access_token": "t", "external_post_id": "p1"},
        }
        with pytest.raises(DestinationProviderNotImplementedError):
            await method(**kwargs_by_method[method_name])


class TestFacebookAuthorizationUrl:
    def test_builds_expected_url(self, monkeypatch):
        monkeypatch.setenv("META_APP_ID", "999")
        get_settings.cache_clear()

        provider = FacebookDestinationProvider()
        url = provider.get_authorization_url(state="xyz", redirect_uri="https://app.example.com/oauth/facebook/callback")

        parsed = urlsplit(url)
        assert parsed.netloc == "www.facebook.com"
        query = parse_qs(parsed.query)
        assert query["client_id"] == ["999"]
        scopes = query["scope"][0].split(",")
        assert "pages_manage_posts" in scopes
        assert "pages_show_list" in scopes

    def test_missing_app_id_raises_configuration_error(self, monkeypatch):
        monkeypatch.delenv("META_APP_ID", raising=False)
        get_settings.cache_clear()
        provider = FacebookDestinationProvider()
        with pytest.raises(DestinationProviderConfigurationError):
            provider.get_authorization_url(state="abc", redirect_uri="https://example.com/cb")


class TestTikTokAuthorizationUrl:
    def test_builds_expected_url(self, monkeypatch):
        monkeypatch.setenv("TIKTOK_CLIENT_KEY", "tt-client-key")
        get_settings.cache_clear()

        provider = TikTokDestinationProvider()
        url = provider.get_authorization_url(state="s1", redirect_uri="https://app.example.com/oauth/tiktok/callback")

        parsed = urlsplit(url)
        assert parsed.scheme == "https"
        assert parsed.netloc == "www.tiktok.com"
        assert parsed.path == "/v2/auth/authorize/"

        query = parse_qs(parsed.query)
        assert query["client_key"] == ["tt-client-key"]
        assert query["state"] == ["s1"]
        scopes = query["scope"][0].split(",")
        assert "video.publish" in scopes
        assert "user.info.basic" in scopes

    def test_missing_client_key_raises_configuration_error(self, monkeypatch):
        monkeypatch.delenv("TIKTOK_CLIENT_KEY", raising=False)
        get_settings.cache_clear()
        provider = TikTokDestinationProvider()
        with pytest.raises(DestinationProviderConfigurationError, match="TIKTOK_CLIENT_KEY"):
            provider.get_authorization_url(state="abc", redirect_uri="https://example.com/cb")

    async def test_publish_video_not_implemented(self, monkeypatch):
        monkeypatch.setenv("TIKTOK_CLIENT_KEY", "tt-client-key")
        get_settings.cache_clear()
        provider = TikTokDestinationProvider()
        with pytest.raises(DestinationProviderNotImplementedError):
            await provider.publish_video(access_token="t", video_url="https://example.com/v.mp4", caption=None)
