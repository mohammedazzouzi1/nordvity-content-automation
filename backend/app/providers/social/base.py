"""Provider abstraction for social platforms.

A `SocialProvider` is the only thing in this codebase that is allowed to
know how a specific social platform's URLs/content are shaped. Concrete
providers (Instagram, TikTok, Facebook, ...) implement this contract.
Persistence, HTTP routing, and background jobs are deliberately kept out of
providers — a provider's job is only to validate a source and, where a real
integration exists, talk to the platform.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from app.models.enums import Platform
from app.services.url_normalization import NormalizedSourceURL, normalize_source_url

if TYPE_CHECKING:
    from app.models.source import Source


class ProviderError(Exception):
    """Base class for all provider-layer errors."""


class UnsupportedPlatformError(ProviderError):
    """Raised when no provider is registered for a requested platform."""


class ProviderNotImplementedError(ProviderError):
    """Raised by a provider that has no real platform integration yet."""


class ProviderUnavailableError(ProviderError):
    """Raised when a provider cannot currently reach the platform."""


class ProviderDataError(ProviderError):
    """Raised when a provider receives/returns data that cannot be trusted."""


@dataclass(frozen=True)
class SourceMetadata:
    """Metadata about a Source's underlying platform account."""

    external_id: str | None
    display_name: str | None = None


@dataclass(frozen=True)
class DiscoveredVideo:
    """A single video discovered on a source, before persistence."""

    external_id: str
    source_url: str
    caption: str | None = None
    published_at: datetime | None = None


class SocialProvider(ABC):
    """Contract every social platform provider must implement."""

    platform: ClassVar[Platform]

    def validate_source(self, profile_url: str) -> NormalizedSourceURL:
        """Validates and normalizes a source profile URL for this platform.

        Shared across providers since URL shape validation does not depend
        on having a real platform integration. Subclasses may override this
        if a platform ever needs custom validation beyond URL shape.
        """
        return normalize_source_url(self.platform, profile_url)

    @abstractmethod
    async def fetch_source_metadata(self, source: "Source") -> SourceMetadata:
        """Fetches metadata about the source's platform account."""

    @abstractmethod
    async def discover_videos(self, source: "Source") -> list[DiscoveredVideo]:
        """Returns videos discovered on the given source."""

    @abstractmethod
    async def fetch_video_metadata(
        self, source: "Source", external_id: str
    ) -> DiscoveredVideo:
        """Fetches metadata for a single, already-known video."""
