"""Facebook destination provider: publishing a video to a Facebook Page via
the Meta Graph API (developers.facebook.com/docs/video-api/guides/publishing).

Shares the same Meta app / OAuth dialog as InstagramDestinationProvider
(both are Graph API surfaces) but a different scope set and a genuinely
different publish mechanism -- Facebook Page video publishing supports a
real resumable binary upload (POST /{page-id}/videos), unlike Instagram's
URL-only container model. That difference is exactly why this is its own
provider rather than InstagramDestinationProvider with a platform flag.

STATUS (per method, as of this module's introduction):
- get_authorization_url: IMPLEMENTED (pure URL construction, no network
  call).
- exchange_code / refresh_token / get_account / validate_connection /
  publish_video / get_publication_status: NOT YET IMPLEMENTED -- needs
  verification against a real Meta app + a real connected Facebook Page,
  which this environment does not have.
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
from app.providers.destinations.instagram import OAUTH_DIALOG_URL

# pages_show_list: enumerate the Pages our token has access to.
# pages_read_engagement + pages_manage_posts: read Page info and publish
# to it, per Meta's Video API publishing guide's documented prerequisites.
REQUIRED_SCOPES = (
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
)


class FacebookDestinationProvider(DestinationProvider):
    platform = Platform.FACEBOOK

    def __init__(self) -> None:
        self._settings = get_settings()

    def get_authorization_url(self, *, state: str, redirect_uri: str) -> str:
        if not self._settings.meta_app_id:
            raise DestinationProviderConfigurationError(
                "Facebook destination connections are not configured: META_APP_ID must be set."
            )
        params = {
            "client_id": self._settings.meta_app_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": ",".join(REQUIRED_SCOPES),
            "response_type": "code",
        }
        base = OAUTH_DIALOG_URL.format(version=self._settings.instagram_api_version)
        return f"{base}?{urlencode(params)}"

    async def exchange_code(self, *, code: str, redirect_uri: str) -> AuthorizedToken:
        raise DestinationProviderNotImplementedError(
            "Facebook token exchange is not yet implemented -- needs verification "
            "against a real Meta app."
        )

    async def refresh_token(self, *, refresh_token: str) -> AuthorizedToken:
        raise DestinationProviderNotImplementedError(
            "Facebook long-lived token refresh is not yet implemented."
        )

    async def get_account(self, *, access_token: str) -> DestinationAccountInfo:
        raise DestinationProviderNotImplementedError(
            "Resolving the connected Facebook Page (via /me/accounts) is not yet "
            "implemented."
        )

    async def validate_connection(self, *, access_token: str) -> bool:
        raise DestinationProviderNotImplementedError(
            "Facebook connection validation is not yet implemented."
        )

    async def publish_video(
        self, *, access_token: str, video_url: str, caption: str | None
    ) -> PublishOutcome:
        raise DestinationProviderNotImplementedError(
            "Facebook Page video publishing (POST /{page-id}/videos, resumable upload) "
            "is not yet implemented."
        )

    async def get_publication_status(
        self, *, access_token: str, external_post_id: str
    ) -> PublicationStatusResult:
        raise DestinationProviderNotImplementedError(
            "Facebook publish-status polling is not yet implemented."
        )
