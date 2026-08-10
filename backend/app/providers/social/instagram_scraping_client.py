"""Low-level HTTP adapter for scraping a public Instagram profile page.

This is the **current** Instagram discovery mechanism (product decision:
scraping now, official API later — see `instagram_client.py` for the
retained-but-currently-unused API adapter). It owns exactly one thing:
fetching a specific, explicitly-given public profile page and extracting
whatever public post data Instagram embeds in the page HTML, translating
failures into the shared provider error types. It returns raw dicts in the
same shape `instagram_client.py` uses (id, media_type, permalink, caption,
timestamp) so `InstagramProvider`'s mapping logic is shared by both clients
unchanged — swapping which client is used does not require touching the
provider's video-eligibility rules, `ingestion_service`, or the database
layer.

Scope, deliberately narrow:

- Operates ONLY on the single username it is given by the caller (always
  the explicitly configured `Source.external_id`/profile URL). There is no
  search, hashtag, or "suggested accounts" capability here at all — the
  account to scrape is always chosen by us, never discovered.
- Issues a single, plain, unauthenticated GET request to the public profile
  page. No login, no session cookies, no proxy rotation, no CAPTCHA
  solving, no fingerprint spoofing. A conventional desktop browser
  `User-Agent` header is sent only because Instagram serves no usable
  markup at all to clients that omit one — that is ordinary content
  negotiation, not evasion of any protection mechanism.
- If Instagram responds with anything that looks like a login wall,
  challenge, block, or rate limit, this client fails cleanly with a
  `ProviderUnavailableError`/`ProviderDataError` — it never attempts to
  work around that response.
- Only the first page of recent posts embedded in the profile page is
  read; there is no further pagination against private/internal GraphQL
  endpoints. This is a known, accepted limitation of scraping the public
  page rather than an oversight.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import httpx

from app.providers.social.base import (
    ProviderAccountIneligibleError,
    ProviderDataError,
    ProviderUnavailableError,
)

# Instagram usernames are letters, digits, periods, and underscores.
_VALID_USERNAME = re.compile(r"^[A-Za-z0-9._]{1,64}$")

_BASE_URL = "https://www.instagram.com"

# A conventional desktop browser User-Agent. Instagram serves near-empty
# markup to requests without one; this is ordinary content negotiation, not
# fingerprint spoofing or bot-detection evasion.
_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

# The legacy embedded-state script tag public profile pages use to inline
# the first page of profile + recent-post data as JSON.
_SHARED_DATA_RE = re.compile(
    r"window\._sharedData\s*=\s*(\{.*?\});</script>", re.DOTALL
)

# Normalizes Instagram's internal __typename values to the same media_type
# vocabulary instagram_client.py's Business Discovery items use, so raw
# items from either client are indistinguishable to InstagramProvider.
# GraphSidecar (carousels) is deliberately not treated as a video — whether
# a carousel contains video children isn't reliably knowable at this data
# depth, and guessing would risk fabricating video entries for image
# carousels (same conservative rule the API client applies to
# CAROUSEL_ALBUM).
_TYPENAME_TO_MEDIA_TYPE = {
    "GraphVideo": "VIDEO",
    "GraphImage": "IMAGE",
    "GraphSidecar": "CAROUSEL_ALBUM",
}

DEFAULT_TIMEOUT_SECONDS = 10.0


class InstagramScrapingClient:
    """Thin adapter that scrapes a single, caller-specified public Instagram
    profile page. Never used for open-ended discovery — the username is
    always supplied by the caller from a configured Source."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._http_client = http_client or httpx.AsyncClient(
            timeout=timeout, headers=_DEFAULT_HEADERS, follow_redirects=True
        )

    async def get_account(self, username: str) -> dict:
        """Returns raw profile fields scraped from `username`'s public page."""
        user = await self._fetch_user(username)
        return user

    async def get_media(self, username: str) -> list[dict]:
        """Returns raw media items scraped from `username`'s public page.

        Only the posts embedded on the profile page itself are returned —
        no further pagination is attempted (see module docstring).
        """
        user = await self._fetch_user(username)
        timeline = user.get("edge_owner_to_timeline_media") or {}
        edges = timeline.get("edges") or []
        return [self._to_raw_item(edge.get("node") or {}) for edge in edges if isinstance(edge, dict)]

    async def _fetch_user(self, username: str) -> dict:
        safe_username = self._safe_username(username)
        response = await self._get(f"{_BASE_URL}/{safe_username}/")
        self._check_not_login_wall(response)
        shared_data = self._extract_shared_data(response.text)
        user = self._extract_user_node(shared_data, username)
        if user.get("is_private"):
            raise ProviderAccountIneligibleError(
                f"Instagram account '@{username}' is private: only public profiles "
                "can be scraped."
            )
        return user

    @staticmethod
    def _to_raw_item(node: dict) -> dict:
        typename = node.get("__typename")
        media_type = _TYPENAME_TO_MEDIA_TYPE.get(typename, typename)
        shortcode = node.get("shortcode")
        caption_edges = ((node.get("edge_media_to_caption") or {}).get("edges")) or []
        caption = None
        if caption_edges and isinstance(caption_edges[0], dict):
            caption = (caption_edges[0].get("node") or {}).get("text") or None

        return {
            "id": node.get("id") or "",
            "media_type": media_type,
            "permalink": f"{_BASE_URL}/p/{shortcode}/" if shortcode else "",
            "caption": caption,
            "timestamp": InstagramScrapingClient._to_iso_timestamp(node.get("taken_at_timestamp")),
        }

    @staticmethod
    def _to_iso_timestamp(value: object) -> str | None:
        if not isinstance(value, (int, float)):
            return None
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None

    @staticmethod
    def _safe_username(username: str) -> str:
        if not username or not _VALID_USERNAME.match(username):
            raise ProviderDataError(
                "Source has no valid Instagram username on record to scrape."
            )
        return username

    @staticmethod
    def _check_not_login_wall(response: httpx.Response) -> None:
        # An unauthenticated request that Instagram redirects to its login
        # page cannot be scraped further without authenticating, which this
        # client deliberately does not do.
        if str(response.url).rstrip("/").endswith("/accounts/login"):
            raise ProviderUnavailableError(
                "Instagram redirected this request to a login page; the profile "
                "cannot be scraped without authenticating, which this integration "
                "does not do."
            )

    @staticmethod
    def _extract_shared_data(html: str) -> dict:
        match = _SHARED_DATA_RE.search(html)
        if match is None:
            raise ProviderDataError(
                "Could not find Instagram's embedded profile data on the page; "
                "the page layout may have changed or the request was blocked."
            )
        try:
            return json.loads(match.group(1))
        except ValueError as exc:
            raise ProviderDataError(
                "Instagram's embedded profile data was not valid JSON."
            ) from exc

    @staticmethod
    def _extract_user_node(shared_data: dict, username: str) -> dict:
        try:
            profile_pages = shared_data["entry_data"]["ProfilePage"]
            user = profile_pages[0]["graphql"]["user"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderDataError(
                f"Instagram's embedded profile data for '@{username}' did not "
                "contain the expected profile structure."
            ) from exc
        if not isinstance(user, dict):
            raise ProviderDataError(
                f"Instagram's embedded profile data for '@{username}' had an "
                "unexpected shape."
            )
        return user

    async def _get(self, url: str) -> httpx.Response:
        try:
            response = await self._http_client.get(url)
        except httpx.TimeoutException as exc:
            raise ProviderUnavailableError("Instagram profile page request timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                f"Could not reach Instagram: {exc.__class__.__name__}."
            ) from exc

        if response.status_code == 404:
            raise ProviderDataError("Instagram profile page was not found.")
        if response.status_code == 429:
            raise ProviderUnavailableError("Instagram rate-limited this request.")
        if response.status_code >= 500:
            raise ProviderUnavailableError(
                f"Instagram returned a server error (HTTP {response.status_code})."
            )
        if response.status_code >= 400:
            raise ProviderDataError(
                f"Instagram profile page request failed (HTTP {response.status_code})."
            )
        return response
