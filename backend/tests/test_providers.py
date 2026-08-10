"""Tests for the social provider abstraction and registry."""
import pytest

from app.models.enums import Platform
from app.providers.social.base import ProviderNotImplementedError, SocialProvider
from app.providers.social.facebook import FacebookProvider
from app.providers.social.instagram import InstagramProvider
from app.providers.social.registry import get_provider
from app.providers.social.tiktok import TikTokProvider
from app.services.url_normalization import InvalidSourceURLError

PLATFORM_PROVIDERS = {
    Platform.INSTAGRAM: (InstagramProvider, "https://instagram.com/acmehandle/"),
    Platform.TIKTOK: (TikTokProvider, "https://www.tiktok.com/@acmehandle"),
    Platform.FACEBOOK: (FacebookProvider, "https://facebook.com/AcmePage"),
}

# Instagram now has a real discover_videos/fetch_source_metadata
# integration (see test_instagram_provider.py) — these two platforms still
# don't, so the generic "not implemented" tests below only cover them.
NOT_YET_IMPLEMENTED_PLATFORMS = [Platform.TIKTOK, Platform.FACEBOOK]


@pytest.mark.parametrize("platform", list(Platform))
def test_registry_returns_correct_provider_type(platform):
    provider = get_provider(platform)
    expected_cls, _ = PLATFORM_PROVIDERS[platform]
    assert isinstance(provider, expected_cls)
    assert isinstance(provider, SocialProvider)
    assert provider.platform == platform


def test_registry_raises_for_unsupported_platform():
    from app.providers.social.base import UnsupportedPlatformError

    with pytest.raises(UnsupportedPlatformError):
        get_provider("not-a-real-platform")


@pytest.mark.parametrize("platform", list(Platform))
def test_provider_validate_source_accepts_good_url(platform):
    provider = get_provider(platform)
    _, good_url = PLATFORM_PROVIDERS[platform]
    result = provider.validate_source(good_url)
    assert result.platform == platform


@pytest.mark.parametrize("platform", list(Platform))
def test_provider_validate_source_rejects_bad_url(platform):
    provider = get_provider(platform)
    with pytest.raises(InvalidSourceURLError):
        provider.validate_source("not-a-url")


@pytest.mark.parametrize("platform", NOT_YET_IMPLEMENTED_PLATFORMS)
async def test_provider_discover_videos_not_implemented(platform):
    provider = get_provider(platform)
    with pytest.raises(ProviderNotImplementedError):
        await provider.discover_videos(source=None)


@pytest.mark.parametrize("platform", NOT_YET_IMPLEMENTED_PLATFORMS)
async def test_provider_fetch_source_metadata_not_implemented(platform):
    provider = get_provider(platform)
    with pytest.raises(ProviderNotImplementedError):
        await provider.fetch_source_metadata(source=None)


@pytest.mark.parametrize("platform", list(Platform))
async def test_provider_fetch_video_metadata_not_implemented(platform):
    provider = get_provider(platform)
    with pytest.raises(ProviderNotImplementedError):
        await provider.fetch_video_metadata(source=None, external_id="abc")


@pytest.mark.parametrize("platform", NOT_YET_IMPLEMENTED_PLATFORMS)
async def test_provider_get_video_download_url_not_implemented(platform):
    provider = get_provider(platform)
    with pytest.raises(ProviderNotImplementedError):
        await provider.get_video_download_url(
            source=None, external_id="abc", source_url="https://example.com/p/abc/"
        )
