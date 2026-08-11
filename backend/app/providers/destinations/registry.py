"""Maps a Platform to its destination (publishing) provider implementation.

Mirrors app/providers/social/registry.py's role exactly, for the parallel
destination-provider family -- the single place that needs to change when
a new destination platform is added.
"""
from app.models.enums import Platform
from app.providers.destinations.base import DestinationProvider, UnsupportedDestinationPlatformError
from app.providers.destinations.facebook import FacebookDestinationProvider
from app.providers.destinations.instagram import InstagramDestinationProvider
from app.providers.destinations.tiktok import TikTokDestinationProvider

_PROVIDERS: dict[Platform, type[DestinationProvider]] = {
    Platform.INSTAGRAM: InstagramDestinationProvider,
    Platform.FACEBOOK: FacebookDestinationProvider,
    Platform.TIKTOK: TikTokDestinationProvider,
}


def get_destination_provider(platform: Platform) -> DestinationProvider:
    provider_cls = _PROVIDERS.get(platform)
    if provider_cls is None:
        raise UnsupportedDestinationPlatformError(
            f"No destination provider registered for platform '{platform}'."
        )
    return provider_cls()
