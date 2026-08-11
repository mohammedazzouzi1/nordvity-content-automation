"""TikTok destination provider: publishing to a TikTok account via the
Content Posting API (developers.tiktok.com/doc/content-posting-api-
get-started).

Researched against TikTok's official Content Posting API documentation as
of 2026-08. Key constraints that shape this provider's contract, all
genuinely different from Meta's:

- OAuth 2.0 via TikTok's own v2 authorize endpoint
  (https://www.tiktok.com/v2/auth/authorize/), entirely separate from
  Meta -- its own client_key/client_secret, registered in the TikTok
  Developer Portal, not reused across platforms.
- The redirect_uri MUST be a real HTTPS URL; TikTok rejects
  localhost/127.0.0.1/*.local outright, even during development. A real
  deployed callback endpoint (or a tunnel) is required before this flow
  can be exercised at all -- a genuine environment prerequisite, not a
  bug in this provider.
- Two distinct publish flows: Direct Post (publishes immediately to the
  account's profile) vs. Upload to Inbox / "Creator Post" (sends to the
  user's TikTok inbox for them to review and finish publishing manually
  inside the TikTok app). They need different scopes
  (`video.publish` vs. `video.upload`) and have different
  "confirmed published" semantics -- publish_video's PublishOutcome must
  reflect which flow actually ran, not conflate the two.
- Video source is either PULL_FROM_URL (TikTok's servers fetch the video
  themselves -- the URL's domain must be pre-verified in the TikTok
  Developer Portal via a meta tag or DNS TXT record) or FILE_UPLOAD (this
  app streams/chunks the video bytes to an upload URL TikTok issues).
  FILE_UPLOAD avoids the "our video endpoint must be public" problem
  PULL_FROM_URL and Instagram's container model both share -- worth
  preferring once implemented, but that's an implementation choice for
  when this method is actually built, not decided here.
- Video constraints: MP4/WebM/MOV container, <=4GB, 3-600 seconds.

STATUS (per method, as of this module's introduction):
- get_authorization_url: IMPLEMENTED (pure URL construction, no network
  call).
- exchange_code / refresh_token / get_account / validate_connection /
  publish_video / get_publication_status: NOT YET IMPLEMENTED -- needs
  verification against a real TikTok Developer app (which itself requires
  TikTok's app-review process for the `video.publish` scope before Direct
  Post is even usable) that this environment does not have.
"""
from __future__ import annotations

from urllib.parse import urlencode

from app.core.config import get_settings
from app.models.enums import Platform
from app.providers.destinations.base import (
    AuthorizedToken,
    DestinationAccountInfo,
    DestinationProvider,
    DestinationProviderConfigurationError,
    DestinationProviderNotImplementedError,
    PublicationStatusResult,
    PublishOutcome,
)

OAUTH_AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"

# video.publish: Direct Post to the account's own profile.
# video.upload: Upload to Inbox (creator finishes publishing manually).
# user.info.basic: resolve the connected account's identity (get_account).
# Both publish scopes are requested so either flow is usable once
# publish_video is implemented -- video.publish specifically requires
# TikTok's app-review/audit before it is actually granted, a genuine
# external approval process this codebase cannot shortcut.
REQUIRED_SCOPES = ("user.info.basic", "video.publish", "video.upload")


class TikTokDestinationProvider(DestinationProvider):
    platform = Platform.TIKTOK

    def __init__(self) -> None:
        self._settings = get_settings()

    def get_authorization_url(self, *, state: str, redirect_uri: str) -> str:
        if not self._settings.tiktok_client_key:
            raise DestinationProviderConfigurationError(
                "TikTok destination connections are not configured: TIKTOK_CLIENT_KEY must be set."
            )
        params = {
            "client_key": self._settings.tiktok_client_key,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": ",".join(REQUIRED_SCOPES),
            "response_type": "code",
        }
        return f"{OAUTH_AUTHORIZE_URL}?{urlencode(params)}"

    async def exchange_code(self, *, code: str, redirect_uri: str) -> AuthorizedToken:
        raise DestinationProviderNotImplementedError(
            "TikTok token exchange (POST /v2/oauth/token/) is not yet implemented -- "
            "needs verification against a real TikTok Developer app."
        )

    async def refresh_token(self, *, refresh_token: str) -> AuthorizedToken:
        raise DestinationProviderNotImplementedError(
            "TikTok refresh_token exchange (POST /v2/oauth/token/ with "
            "grant_type=refresh_token) is not yet implemented."
        )

    async def get_account(self, *, access_token: str) -> DestinationAccountInfo:
        raise DestinationProviderNotImplementedError(
            "Resolving the connected TikTok account (POST /v2/user/info/) is not yet "
            "implemented."
        )

    async def validate_connection(self, *, access_token: str) -> bool:
        raise DestinationProviderNotImplementedError(
            "TikTok connection validation is not yet implemented."
        )

    async def publish_video(
        self, *, access_token: str, video_url: str, caption: str | None
    ) -> PublishOutcome:
        raise DestinationProviderNotImplementedError(
            "Neither TikTok publish flow (Direct Post via PULL_FROM_URL/FILE_UPLOAD, or "
            "Upload to Inbox) is implemented yet. Direct Post additionally requires "
            "TikTok's own app-review approval of the video.publish scope before it can "
            "be used at all, regardless of this codebase's own readiness."
        )

    async def get_publication_status(
        self, *, access_token: str, external_post_id: str
    ) -> PublicationStatusResult:
        raise DestinationProviderNotImplementedError(
            "TikTok publish-status polling (POST /v2/post/publish/status/fetch/) is not "
            "yet implemented."
        )
