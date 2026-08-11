"""Instagram destination provider: publishing to an Instagram Business or
Creator account via the Meta Graph API's Instagram Platform (Content
Publishing) surface.

Researched against Meta's official "Instagram Platform" developer
documentation (developers.facebook.com/docs/instagram-platform/
content-publishing/) as of 2026-08. Key constraints that shape this
provider's contract:

- OAuth is Meta's standard "Facebook Login for Business" dialog (shared
  with FacebookDestinationProvider -- both are Graph API surfaces under
  the same Meta app). Required scopes for publishing:
  `instagram_basic`, `instagram_content_publish`, plus the Page-level
  `pages_show_list` and `pages_read_engagement` (needed just to resolve
  which Instagram Business Account is linked to which Facebook Page --
  without them the IG user id can't even be looked up).
- An Instagram account must be a Business or Creator account linked to a
  Facebook Page to be published to via this API at all -- a personal
  account is not supported by the platform, full stop; that is a
  DestinationCapabilityUnsupportedError, not something this provider can
  work around.
- Publishing is a two-step "container" model, not a single call:
  POST /{ig-user-id}/media creates a container referencing a *URL* Meta's
  servers will fetch the video from (not a direct binary upload), then
  POST /{ig-user-id}/media_publish publishes that container. An
  unpublished container expires after 24 hours.

STATUS (per method, as of this module's introduction):
- get_authorization_url: IMPLEMENTED (pure URL construction, no network
  call -- see this module's tests).
- exchange_code / refresh_token / get_account / validate_connection /
  publish_video / get_publication_status: NOT YET IMPLEMENTED. Each needs
  real Graph API request/response handling verified against a real Meta
  app + a real connected Instagram Business account, which this
  environment does not have. Raises DestinationProviderNotImplementedError
  until that verification happens.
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

OAUTH_DIALOG_URL = "https://www.facebook.com/{version}/dialog/oauth"

# instagram_basic + instagram_content_publish: read the linked IG account
# and publish to it. pages_show_list + pages_read_engagement: required
# just to resolve which Page (and therefore which IG Business Account) our
# token has access to -- Meta's own documented prerequisite, not this
# app's choice.
REQUIRED_SCOPES = (
    "instagram_basic",
    "instagram_content_publish",
    "pages_show_list",
    "pages_read_engagement",
)


class InstagramDestinationProvider(DestinationProvider):
    platform = Platform.INSTAGRAM

    def __init__(self) -> None:
        self._settings = get_settings()

    def get_authorization_url(self, *, state: str, redirect_uri: str) -> str:
        if not self._settings.meta_app_id:
            raise DestinationProviderConfigurationError(
                "Instagram destination connections are not configured: META_APP_ID must be set."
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
            "Instagram token exchange (GET /{version}/oauth/access_token) is not yet "
            "implemented -- needs verification against a real Meta app."
        )

    async def refresh_token(self, *, refresh_token: str) -> AuthorizedToken:
        raise DestinationProviderNotImplementedError(
            "Instagram long-lived token refresh (GET /oauth/access_token with "
            "grant_type=fb_exchange_token) is not yet implemented."
        )

    async def get_account(self, *, access_token: str) -> DestinationAccountInfo:
        raise DestinationProviderNotImplementedError(
            "Resolving the connected Instagram Business Account (via /me/accounts -> "
            "Page -> instagram_business_account) is not yet implemented."
        )

    async def validate_connection(self, *, access_token: str) -> bool:
        raise DestinationProviderNotImplementedError(
            "Instagram connection validation is not yet implemented."
        )

    async def publish_video(
        self, *, access_token: str, video_url: str, caption: str | None
    ) -> PublishOutcome:
        raise DestinationProviderNotImplementedError(
            "Instagram's two-step container/media_publish flow is not yet implemented. "
            "Also blocked on a genuine deployment gap: video_url must be publicly, "
            "anonymously fetchable over HTTPS for Meta's servers to pull from -- see "
            "DestinationProvider.publish_video's docstring."
        )

    async def get_publication_status(
        self, *, access_token: str, external_post_id: str
    ) -> PublicationStatusResult:
        raise DestinationProviderNotImplementedError(
            "Instagram publish-status polling (GET /{container-id}?fields=status_code) "
            "is not yet implemented."
        )
