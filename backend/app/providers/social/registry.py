"""Maps a Platform to its social provider implementation.

The single place that needs to change when a new platform provider is
added — nothing else in the codebase should import a concrete provider
class directly.
"""
from app.models.enums import Platform
from app.providers.social.base import SocialProvider, UnsupportedPlatformError
from app.providers.social.facebook import FacebookProvider
from app.providers.social.instagram import InstagramProvider
from app.providers.social.tiktok import TikTokProvider

_PROVIDERS: dict[Platform, SocialProvider] = {
    Platform.INSTAGRAM: InstagramProvider(),
    Platform.TIKTOK: TikTokProvider(),
    Platform.FACEBOOK: FacebookProvider(),
}


def get_provider(platform: Platform) -> SocialProvider:
    provider = _PROVIDERS.get(platform)
    if provider is None:
        raise UnsupportedPlatformError(f"No provider registered for platform '{platform}'.")
    return provider
