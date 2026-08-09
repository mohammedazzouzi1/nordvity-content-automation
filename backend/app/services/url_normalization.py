"""Social source URL validation and normalization.

Pure, framework-independent logic: given a claimed platform and a raw
profile URL, decide whether it is a URL form we can confidently support,
and normalize it (host casing, "www.", trailing slash, tracking/query
parameters) into a canonical form.

Deliberately conservative: URL forms that aren't clearly understood are
REJECTED with a specific error rather than guessed at. This module has no
knowledge of FastAPI, the database, or providers, so it can be tested and
reused directly.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from app.models.enums import Platform


class InvalidSourceURLError(ValueError):
    """Raised when a source URL cannot be confidently validated/normalized."""


@dataclass(frozen=True)
class NormalizedSourceURL:
    """The result of successfully validating a source profile URL."""

    platform: Platform
    normalized_url: str
    external_id: str | None
    """Best-effort platform account handle/id extracted from the URL."""


def normalize_source_url(platform: Platform, raw_url: str) -> NormalizedSourceURL:
    """Validates and normalizes a source profile URL for the given platform.

    Raises InvalidSourceURLError with a specific, user-facing reason when
    the URL cannot be confidently supported.
    """
    raw_url = (raw_url or "").strip()
    if not raw_url:
        raise InvalidSourceURLError("Source URL must not be empty.")

    parts = urlsplit(raw_url)
    if parts.scheme not in ("http", "https"):
        raise InvalidSourceURLError(
            f"Unsupported URL scheme '{parts.scheme or '(none)'}'; expected http or https."
        )
    if not parts.netloc:
        raise InvalidSourceURLError("URL is missing a host.")

    handler = _NORMALIZERS.get(platform)
    if handler is None:
        raise InvalidSourceURLError(f"Unsupported platform: '{platform}'.")
    return handler(parts)


def _normalize_instagram(parts) -> NormalizedSourceURL:
    host = _strip_www(parts.netloc.lower())
    if host != "instagram.com":
        raise InvalidSourceURLError(f"'{parts.netloc}' is not an instagram.com URL.")

    segments = _path_segments(parts.path)
    if not segments:
        raise InvalidSourceURLError("Instagram source URL is missing a profile handle.")

    handle = segments[0]
    if handle.lower() in {"p", "reel", "reels", "tv", "stories", "explore"}:
        raise InvalidSourceURLError(
            "Only Instagram profile URLs (e.g. https://www.instagram.com/handle/) are "
            "supported as sources, not individual post/reel URLs."
        )

    normalized = f"https://www.instagram.com/{handle}/"
    return NormalizedSourceURL(Platform.INSTAGRAM, normalized, handle)


def _normalize_tiktok(parts) -> NormalizedSourceURL:
    host = _strip_www(parts.netloc.lower())
    if host != "tiktok.com":
        raise InvalidSourceURLError(f"'{parts.netloc}' is not a tiktok.com URL.")

    segments = _path_segments(parts.path)
    if not segments or not segments[0].startswith("@"):
        raise InvalidSourceURLError(
            "TikTok source URL must be a profile URL in the form "
            "https://www.tiktok.com/@handle."
        )

    handle = segments[0]
    normalized = f"https://www.tiktok.com/{handle}"
    return NormalizedSourceURL(Platform.TIKTOK, normalized, handle.lstrip("@"))


def _normalize_facebook(parts) -> NormalizedSourceURL:
    host = _strip_www(parts.netloc.lower())
    if host not in {"facebook.com", "fb.com"}:
        raise InvalidSourceURLError(f"'{parts.netloc}' is not a Facebook URL.")

    segments = _path_segments(parts.path)

    if segments and segments[0] == "profile.php":
        page_id = _query_param(parts.query, "id")
        if not page_id:
            raise InvalidSourceURLError(
                "Facebook 'profile.php' URL is missing its 'id' query parameter."
            )
        normalized = f"https://www.facebook.com/profile.php?id={page_id}"
        return NormalizedSourceURL(Platform.FACEBOOK, normalized, page_id)

    if not segments:
        raise InvalidSourceURLError("Facebook source URL is missing a page name.")

    page_name = segments[0]
    if page_name.lower() in {"watch", "groups", "events", "photo.php", "story.php"}:
        raise InvalidSourceURLError(
            "Only Facebook Page URLs (e.g. https://www.facebook.com/pagename/) are "
            "supported as sources, not this URL form."
        )

    normalized = f"https://www.facebook.com/{page_name}/"
    return NormalizedSourceURL(Platform.FACEBOOK, normalized, page_name)


def _strip_www(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def _path_segments(path: str) -> list[str]:
    return [segment for segment in path.split("/") if segment]


def _query_param(query: str, name: str) -> str | None:
    values = parse_qs(query).get(name)
    return values[0] if values else None


_NORMALIZERS = {
    Platform.INSTAGRAM: _normalize_instagram,
    Platform.TIKTOK: _normalize_tiktok,
    Platform.FACEBOOK: _normalize_facebook,
}
