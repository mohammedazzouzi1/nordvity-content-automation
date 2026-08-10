"""Facebook social provider.

No real Facebook integration exists yet. URL validation/normalization is
fully implemented (see `SocialProvider.validate_source`); discovery and
metadata fetching raise `ProviderNotImplementedError` until a real,
authorized integration is built in a future milestone.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.models.enums import Platform
from app.providers.social.base import (
    DiscoveredVideo,
    ProviderNotImplementedError,
    SocialProvider,
    SourceMetadata,
)

if TYPE_CHECKING:
    from app.models.source import Source


class FacebookProvider(SocialProvider):
    platform = Platform.FACEBOOK

    async def fetch_source_metadata(self, source: "Source") -> SourceMetadata:
        raise ProviderNotImplementedError(
            "Facebook source metadata fetching is not implemented yet."
        )

    async def discover_videos(self, source: "Source") -> list[DiscoveredVideo]:
        raise ProviderNotImplementedError(
            "Facebook video discovery is not implemented yet."
        )

    async def fetch_video_metadata(
        self, source: "Source", external_id: str
    ) -> DiscoveredVideo:
        raise ProviderNotImplementedError(
            "Facebook video metadata fetching is not implemented yet."
        )

    async def get_video_download_url(
        self, source: "Source", external_id: str, source_url: str
    ) -> str:
        raise ProviderNotImplementedError(
            "Facebook video download is not implemented yet."
        )
