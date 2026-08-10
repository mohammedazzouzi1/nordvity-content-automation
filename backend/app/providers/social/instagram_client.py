"""Low-level HTTP adapter for Instagram's Business Discovery API.

**Not used by the current discovery flow.** Product decision: Instagram
discovery currently uses web scraping (`instagram_scraping_client.py`,
`InstagramScrapingClient`), not this API client. This module is kept
isolated, fully functional, and independently tested so a future milestone
can switch `InstagramProvider` back to API-based discovery — via
`InstagramProvider(client=InstagramClient(...))` — without changing
`ingestion_service` or the database layer; both clients return the same raw
item shape. Do not spend further effort extending this as the primary
discovery mechanism.

Owns exactly one thing: making authenticated Graph API requests and
translating HTTP/Graph-API-level failures into the shared provider error
types. Returns raw dicts — it does not know about our domain objects
(DiscoveredVideo, SourceMetadata, Source); that mapping lives in
InstagramProvider.

Business Discovery lets an app, authenticated as its own Instagram
professional (Business/Creator) account, look up another *public
Business or Creator* account's profile fields and recent media by
username, without that account individually authorizing us. It cannot
discover personal (non-professional) accounts, and per Meta's own docs,
a single media object cannot be fetched directly for an account we don't
own — only through this nested business_discovery.media expansion.

See:
https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-discovery/
"""
from __future__ import annotations

import re

import httpx

from app.providers.social.base import (
    ProviderAccountIneligibleError,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderDataError,
    ProviderUnavailableError,
)

# Instagram usernames are letters, digits, periods, and underscores.
_VALID_USERNAME = re.compile(r"^[A-Za-z0-9._]{1,64}$")

ACCOUNT_FIELDS = "id,username,biography,followers_count,media_count"
MEDIA_FIELDS = "id,caption,media_type,media_url,permalink,timestamp"

DEFAULT_PAGE_SIZE = 25
DEFAULT_MAX_PAGES = 3

# Graph API error codes that indicate rate limiting/throttling, mapped to
# ProviderUnavailableError so callers back off and retry later rather than
# treating it as a hard failure.
_RATE_LIMIT_CODES = {4, 17, 32, 613}
# Graph API error codes for authentication/permission failures (invalid or
# expired OAuth token, permission denied) — grouped together per the
# project's error model ("permission/authentication failure -> controlled
# upstream/provider error").
_AUTH_ERROR_CODES = {190, 10}


class InstagramClient:
    """Thin adapter over the Instagram Business Discovery Graph API."""

    def __init__(
        self,
        *,
        access_token: str | None,
        business_account_id: str | None,
        api_version: str = "v21.0",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not access_token or not business_account_id:
            raise ProviderConfigurationError(
                "Instagram integration is not configured: both "
                "INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ACCOUNT_ID "
                "must be set."
            )
        self._access_token = access_token
        self._base_url = f"https://graph.facebook.com/{api_version}/{business_account_id}"
        self._http_client = http_client or httpx.AsyncClient(timeout=10.0)

    async def get_account(self, username: str) -> dict:
        """Returns raw Business Discovery account fields for `username`."""
        safe_username = self._safe_username(username)
        data = await self._get(
            {"fields": f"business_discovery.username({safe_username}){{{ACCOUNT_FIELDS}}}"}
        )
        return self._unwrap_business_discovery(data, username)

    async def get_media(
        self,
        username: str,
        *,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> list[dict]:
        """Returns raw Business Discovery media items for `username`.

        Follows `paging.next` cursors up to `max_pages` pages of at most
        `page_size` items each, stopping cleanly when there is no next
        page or the page limit is reached (never unbounded).
        """
        safe_username = self._safe_username(username)
        fields = (
            f"business_discovery.username({safe_username})"
            f"{{media.limit({page_size}){{{MEDIA_FIELDS}}}}}"
        )
        data = await self._get({"fields": fields})
        account = self._unwrap_business_discovery(data, username)

        media_block = account.get("media") or {}
        items = list(media_block.get("data") or [])
        next_url = (media_block.get("paging") or {}).get("next")

        pages_fetched = 1
        while next_url and pages_fetched < max_pages:
            page = await self._get_url(next_url)
            page_items = page.get("data") or []
            if not page_items:
                break
            items.extend(page_items)
            next_url = (page.get("paging") or {}).get("next")
            pages_fetched += 1

        return items

    @staticmethod
    def _safe_username(username: str) -> str:
        if not username or not _VALID_USERNAME.match(username):
            raise ProviderDataError(
                "Source has no valid Instagram username on record to discover."
            )
        return username

    @staticmethod
    def _unwrap_business_discovery(data: dict, username: str) -> dict:
        account = data.get("business_discovery")
        if account is None:
            raise ProviderAccountIneligibleError(
                f"Instagram account '@{username}' is not discoverable: Business "
                "Discovery only returns public Business or Creator accounts."
            )
        return account

    async def _get(self, params: dict) -> dict:
        request_params = {**params, "access_token": self._access_token}
        response = await self._send(lambda: self._http_client.get(self._base_url, params=request_params))
        return self._parse_response(response)

    async def _get_url(self, url: str) -> dict:
        # `paging.next` URLs from the Graph API are complete, pre-authenticated
        # request URLs for that edge's next page — no params to add.
        response = await self._send(lambda: self._http_client.get(url))
        return self._parse_response(response)

    @staticmethod
    async def _send(do_request) -> httpx.Response:
        try:
            return await do_request()
        except httpx.TimeoutException as exc:
            raise ProviderUnavailableError("Instagram API request timed out.") from exc
        except httpx.HTTPError as exc:
            # Deliberately use only the exception class name, never str(exc)
            # or the request URL/params — both could contain the access token.
            raise ProviderUnavailableError(
                f"Could not reach the Instagram API: {exc.__class__.__name__}."
            ) from exc

    def _parse_response(self, response: httpx.Response) -> dict:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderDataError(
                "Instagram API returned a response that was not valid JSON."
            ) from exc

        if isinstance(payload, dict) and "error" in payload:
            self._raise_for_graph_error(payload["error"], response.status_code)

        if response.status_code >= 500:
            raise ProviderUnavailableError(
                f"Instagram API returned a server error (HTTP {response.status_code})."
            )
        if response.status_code >= 400:
            raise ProviderDataError(
                f"Instagram API request failed (HTTP {response.status_code})."
            )
        if not isinstance(payload, dict):
            raise ProviderDataError("Instagram API returned an unexpected response shape.")
        return payload

    @staticmethod
    def _raise_for_graph_error(error: dict, status_code: int) -> None:
        # Use only the human-readable "message" field — never echo the raw
        # error payload, which can include request/application details.
        message = error.get("message") or "Instagram API returned an error."
        code = error.get("code")

        if code in _AUTH_ERROR_CODES:
            raise ProviderAuthenticationError(f"Instagram rejected our credentials: {message}")
        if code in _RATE_LIMIT_CODES or status_code >= 500:
            # An unrecognized error code alongside a 5xx status is still an
            # upstream availability problem, not a data-shape problem.
            raise ProviderUnavailableError(f"Instagram API is temporarily unavailable: {message}")
        raise ProviderDataError(f"Instagram API returned an error: {message}")
