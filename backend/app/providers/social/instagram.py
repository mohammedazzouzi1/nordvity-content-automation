"""Instagram social provider.

**Current discovery mechanism: web scraping** of the single, explicitly
configured public profile URL on each Source (`InstagramScrapingClient`).
This is a product decision — the source of truth for *which* accounts get
discovered is always the `Source` row, never any form of search/hashtag/
suggested-account discovery. Scraping only reads publicly accessible pages
and fails cleanly (no CAPTCHA solving, proxy rotation, or other bypass) when
Instagram blocks or challenges the request — see
`instagram_scraping_client.py`.

Meta's official **Business Discovery API** (`instagram_client.py`,
`InstagramClient`) is kept isolated and fully functional, but is *not* used
by the default discovery path. It remains available as a drop-in
replacement — construct `InstagramProvider(client=InstagramClient(...))` —
for a future milestone that switches to API-based discovery, without any
changes to `ingestion_service` or the database layer: both clients return
the same raw item shape (id, media_type, permalink, caption, timestamp)
that `_to_discovered_video` below maps into `DiscoveredVideo`.

`fetch_video_metadata` has no supported implementation on either path yet
and keeps raising `ProviderNotImplementedError`. `get_video_download_url`
resolves a direct, downloadable file URL for an already-discovered video on
demand (never stored — platform CDN URLs are typically short-lived); only
the scraping client implements it today.
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from app.models.enums import Platform
from app.providers.social.base import (
    DiscoveredVideo,
    ProviderDataError,
    ProviderNotImplementedError,
    SocialProvider,
    SourceMetadata,
)
from app.providers.social.instagram_scraping_client import InstagramScrapingClient

if TYPE_CHECKING:
    from app.models.source import Source

# The only media type either client exposes that we treat as a video.
# Carousels/albums are deliberately excluded: whether one contains video
# children isn't reliably knowable at this data depth, and guessing would
# risk fabricating video entries for image carousels.
_ELIGIBLE_MEDIA_TYPE = "VIDEO"


class InstagramDiscoveryClient(Protocol):
    """Structural contract shared by `InstagramScrapingClient` (current) and
    `InstagramClient` (future/API, kept isolated) so `InstagramProvider` can
    use either interchangeably without knowing which one it has."""

    async def get_account(self, username: str) -> dict: ...

    async def get_media(self, username: str) -> list[dict]: ...


class InstagramProvider(SocialProvider):
    platform = Platform.INSTAGRAM

    def __init__(self, client: InstagramDiscoveryClient | None = None) -> None:
        # Accepting an optional client lets tests (or a future milestone)
        # inject a mocked/alternate client directly, the same pattern
        # ingestion_service uses for injecting a fake SocialProvider.
        self._client_override = client

    def _client(self) -> InstagramDiscoveryClient:
        if self._client_override is not None:
            return self._client_override
        # Default discovery path: scraping. No credentials required — see
        # module docstring for how to switch to the API-based client.
        return InstagramScrapingClient()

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
            "for an account we don't own — only bulk discover_videos is supported."
        )

    async def get_video_download_url(
        self, source: "Source", external_id: str, source_url: str
    ) -> str:
        # Only the scraping client can resolve a video file URL today. The
        # retained API client (instagram_client.InstagramClient) is left
        # untouched by this milestone — deliberately not extended here.
        client = self._client()
        if not isinstance(client, InstagramScrapingClient):
            raise ProviderNotImplementedError(
                "Video download URL resolution is only implemented for the "
                "scraping discovery client."
            )
        return await client.get_video_download_url(source_url)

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
