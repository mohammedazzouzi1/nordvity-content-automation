"""Instagram social provider.

Real integration, scoped to what Meta's authorized Instagram Platform API
actually supports: **Business Discovery**. This lets us look up another
account's public data by username, without that account authorizing our
app — but only for public Business/Creator accounts. Personal (regular)
public Instagram accounts have no official discovery path at all; sources
pointing at one will fail with `ProviderAccountIneligibleError`, not be
guessed at or silently skipped.

`fetch_video_metadata` has no supported implementation: Meta's docs are
explicit that a single media object cannot be fetched directly
(`GET /{media-id}`) for an account we don't own — media is only readable
through the nested `business_discovery.media` expansion used by
`discover_videos`. It keeps raising `ProviderNotImplementedError`.
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from app.core.config import get_settings
from app.models.enums import Platform
from app.providers.social.base import (
    DiscoveredVideo,
    ProviderDataError,
    ProviderNotImplementedError,
    SocialProvider,
    SourceMetadata,
)
from app.providers.social.instagram_client import InstagramClient

if TYPE_CHECKING:
    from app.models.source import Source

# The only media type Business Discovery exposes that we treat as a video.
# CAROUSEL_ALBUM is deliberately excluded: whether an album contains video
# children isn't reliably knowable from this API depth, and guessing would
# risk fabricating video entries for image carousels.
_ELIGIBLE_MEDIA_TYPE = "VIDEO"


class InstagramProvider(SocialProvider):
    platform = Platform.INSTAGRAM

    def __init__(self, client: InstagramClient | None = None) -> None:
        # Accepting an optional client lets tests inject a mocked
        # InstagramClient directly, the same pattern ingestion_service uses
        # for injecting a fake SocialProvider.
        self._client_override = client

    def _client(self) -> InstagramClient:
        if self._client_override is not None:
            return self._client_override
        settings = get_settings()
        return InstagramClient(
            access_token=settings.instagram_access_token,
            business_account_id=settings.instagram_business_account_id,
            api_version=settings.instagram_api_version,
        )

    async def fetch_source_metadata(self, source: "Source") -> SourceMetadata:
        username = self._require_username(source)
        account = await self._client().get_account(username)
        return SourceMetadata(
            external_id=account.get("username"),
            display_name=account.get("biography") or None,
        )

    async def discover_videos(self, source: "Source") -> list[DiscoveredVideo]:
        username = self._require_username(source)
        raw_items = await self._client().get_media(username)

        videos: list[DiscoveredVideo] = []
        for item in raw_items:
            video = self._to_discovered_video(item)
            if video is not None:
                videos.append(video)
        return videos

    async def fetch_video_metadata(
        self, source: "Source", external_id: str
    ) -> DiscoveredVideo:
        raise ProviderNotImplementedError(
            "Instagram does not support fetching a single media object directly "
            "for an account we don't own — only discover_videos (Business "
            "Discovery) is supported."
        )

    @staticmethod
    def _require_username(source: "Source") -> str:
        if not source.external_id:
            raise ProviderDataError(
                "Source has no Instagram username on record to discover."
            )
        return source.external_id

    @staticmethod
    def _to_discovered_video(item: dict) -> DiscoveredVideo | None:
        if not isinstance(item, dict):
            return None
        if item.get("media_type") != _ELIGIBLE_MEDIA_TYPE:
            # Not a video (e.g. IMAGE, CAROUSEL_ALBUM) -> ignored, not a
            # failure: it was never a video-discovery candidate.
            return None

        # A video-typed item with a missing id/permalink IS a failure, not
        # something to ignore or fabricate — but ingestion_service already
        # has a validity check that counts exactly this as `failed` in the
        # ingestion summary, so we defer to it here instead of duplicating
        # that logic and losing visibility into the failure.
        return DiscoveredVideo(
            external_id=item.get("id") or "",
            source_url=item.get("permalink") or "",
            caption=item.get("caption") or None,
            published_at=InstagramProvider._parse_timestamp(item.get("timestamp")),
        )

    @staticmethod
    def _parse_timestamp(value: object) -> datetime | None:
        if not isinstance(value, str) or not value:
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
