"""Provider abstraction for destination-account connection and publishing.

Mirrors app/providers/social/base.py and app/providers/ai/base.py
deliberately: a `DestinationProvider` is the only thing in this codebase
allowed to know how a specific platform's OAuth/publishing API is shaped,
and the same typed-error taxonomy pattern is repeated here (its own
`DestinationProvider*` prefix, not a reuse of `Provider*`/`AIProvider*` --
same reasoning ai/base.py's docstring already gives: mirrored, not shared,
so each provider family's error ladder stays independently mappable to
HTTP statuses by its own service layer).

Distinct from `SocialProvider` (app/providers/social/base.py): that
contract is for *source* accounts we only ever read from anonymously (no
credentials, no write access). This one is for *destination* accounts we
have been OAuth-authorized, by the account's own owner, to publish to on
their behalf. A single platform (e.g. Instagram) is read via
`InstagramProvider` (social) and published-to via
`InstagramDestinationProvider` (this module) -- two different concerns
against the same platform, not the same class doing double duty.

Every method here corresponds to something the platform's official API
documents (Meta Graph API / Instagram Platform docs,
developers.facebook.com; TikTok Content Posting API,
developers.tiktok.com) -- researched at the time this module was written
(2026-08). A capability a platform's official API genuinely does not
support must raise `DestinationCapabilityUnsupportedError`, never be
silently no-op'd or simulated. A capability the platform *does* support
but this codebase hasn't implemented/verified yet raises
`DestinationProviderNotImplementedError` -- see each concrete provider's
own docstring for exactly which methods are in which state; grep for
"STATUS:" in instagram.py/facebook.py/tiktok.py for the current per-method
support matrix.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

from app.models.enums import Platform


class DestinationProviderError(Exception):
    """Base class for all destination-provider-layer errors."""


class UnsupportedDestinationPlatformError(DestinationProviderError):
    """Raised when no destination provider is registered for a requested
    platform."""


class DestinationProviderNotImplementedError(DestinationProviderError):
    """Raised by a provider method the platform's API does support, but
    that this codebase has not yet implemented/verified against real
    credentials."""


class DestinationCapabilityUnsupportedError(DestinationProviderError):
    """Raised when the *platform itself* does not officially support the
    requested operation at all (as opposed to
    DestinationProviderNotImplementedError, which means we just haven't
    built it yet). E.g. a platform whose publishing API has no concept of
    "publication status polling" would raise this from
    get_publication_status, not pretend to succeed."""


class DestinationProviderConfigurationError(DestinationProviderError):
    """Raised when our own app-level OAuth client configuration (client
    id/secret, redirect URI) is missing or invalid -- a deployment/setup
    problem on our side, distinct from the platform rejecting a
    well-formed request."""


class DestinationProviderAuthenticationError(DestinationProviderError):
    """Raised when the platform rejects a specific account's credentials
    (invalid/expired/revoked access token, failed refresh) -- as opposed
    to our app-level OAuth client never having been configured at all."""


class DestinationProviderUnavailableError(DestinationProviderError):
    """Raised when the platform's API cannot currently be reached, is
    rate-limiting us, or returned a server error -- from the caller's
    perspective all three call for the same response (back off, retry
    later)."""


class DestinationProviderDataError(DestinationProviderError):
    """Raised when the platform returns a response that cannot be trusted
    or parsed into a structured result."""


@dataclass(frozen=True)
class AuthorizedToken:
    """The credential set returned by a successful OAuth code exchange or
    refresh -- handed straight to social_account_repository.create/
    update_tokens, which encrypts access_token/refresh_token before
    persisting. Never logged, never returned from an API route."""

    access_token: str
    refresh_token: str | None
    expires_at: datetime | None
    scopes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DestinationAccountInfo:
    """Identity of the account an AuthorizedToken grants access to --
    fetched right after token exchange so the app knows *which* account
    was just connected (its platform-native id, for the (partner_id,
    platform, external_account_id) uniqueness check) without asking the
    operator to type it in."""

    external_account_id: str
    username: str | None
    display_name: str | None


@dataclass(frozen=True)
class PublishOutcome:
    """Result of a publish_video call that the platform has *confirmed*
    (never fabricated) -- see publish_video's own docstring for why a
    provider must never return this optimistically."""

    external_post_id: str
    # The platform's own raw status string for this post at publish-call
    # time (e.g. Instagram containers can come back still "IN_PROGRESS" --
    # the caller must not assume PublishOutcome means "live now").
    raw_status: str


@dataclass(frozen=True)
class PublicationStatusResult:
    published: bool
    raw_status: str
    error_message: str | None = None


class DestinationProvider(ABC):
    """Contract every destination (publishing) platform provider must
    implement. See this module's own docstring for the
    DestinationProviderNotImplementedError vs
    DestinationCapabilityUnsupportedError distinction every method below
    must respect."""

    platform: ClassVar[Platform]

    @abstractmethod
    def get_authorization_url(self, *, state: str, redirect_uri: str) -> str:
        """Builds the platform's own OAuth consent-screen URL the operator
        is redirected to. Pure URL construction (client_id from our own
        config + the given state/redirect_uri + this platform's required
        scopes) -- no network call, so this is safe to fully implement and
        unit-test without live credentials, unlike every other method
        here."""

    @abstractmethod
    async def exchange_code(self, *, code: str, redirect_uri: str) -> AuthorizedToken:
        """Exchanges the OAuth callback's authorization code for a real
        access/refresh token. `redirect_uri` must exactly match the one
        used in get_authorization_url -- every platform's token endpoint
        validates this."""

    @abstractmethod
    async def refresh_token(self, *, refresh_token: str) -> AuthorizedToken:
        """Exchanges a still-valid refresh token for a new access token.
        Raises DestinationCapabilityUnsupportedError for a platform whose
        tokens are not refreshable at all (short-lived-token-only
        platforms exist) -- never silently returns the same token back."""

    @abstractmethod
    async def get_account(self, *, access_token: str) -> DestinationAccountInfo:
        """Fetches the identity of the account `access_token` grants
        access to."""

    @abstractmethod
    async def validate_connection(self, *, access_token: str) -> bool:
        """Cheaply confirms `access_token` is still accepted by the
        platform right now -- used to periodically re-verify a connected
        account's health (see SocialAccount.last_verified_at) without a
        full publish attempt. Returns False for an expired/revoked token
        rather than raising, since "not valid" is an expected outcome
        here, not a failure of the check itself; still raises
        DestinationProviderUnavailableError if the platform's API itself
        couldn't be reached to even ask."""

    @abstractmethod
    async def publish_video(
        self, *, access_token: str, video_url: str, caption: str | None
    ) -> PublishOutcome:
        """Publishes an already-transformed video to this account.

        `video_url` must be a publicly, anonymously fetchable HTTPS URL --
        every platform researched here (Instagram/Facebook Graph API,
        TikTok's PULL_FROM_URL source) resolves the video by having its
        own servers fetch it, not by accepting a direct binary upload from
        an arbitrary caller in the simple case. This is a genuine
        deployment requirement this app does not yet satisfy (see
        app/api/videos.py's transformed-file endpoint, which today serves
        the file but isn't necessarily reachable from the public internet
        depending on where this app is deployed) -- documented here as a
        capability boundary, not silently worked around.

        MUST NOT return a PublishOutcome unless the platform's own API
        response confirms the publish call was accepted -- never
        constructed from assumed success. If the platform's response
        leaves the outcome ambiguous (e.g. accepted for async processing,
        not yet live), raw_status must reflect that honestly rather than
        being reported as published.
        """

    @abstractmethod
    async def get_publication_status(
        self, *, access_token: str, external_post_id: str
    ) -> PublicationStatusResult:
        """Polls the platform for whether a previously-submitted publish
        has actually gone live. Some platforms' publish calls are
        synchronous-confirmed (nothing left to poll); such a provider
        should return an already-published PublicationStatusResult
        immediately rather than raising, but must still implement this
        method for callers that always poll once regardless."""
