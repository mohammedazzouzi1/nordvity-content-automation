"""Unit tests for social source URL validation/normalization.

Pure logic, no database or FastAPI involved.
"""
import pytest

from app.models.enums import Platform
from app.services.url_normalization import InvalidSourceURLError, normalize_source_url


def test_instagram_profile_url_normalizes():
    result = normalize_source_url(Platform.INSTAGRAM, "https://instagram.com/acmehandle")
    assert result.normalized_url == "https://www.instagram.com/acmehandle/"
    assert result.external_id == "acmehandle"
    assert result.platform == Platform.INSTAGRAM


def test_instagram_strips_tracking_query_params():
    result = normalize_source_url(
        Platform.INSTAGRAM, "https://www.instagram.com/acmehandle/?utm_source=ig&hl=en"
    )
    assert result.normalized_url == "https://www.instagram.com/acmehandle/"


def test_instagram_trailing_slash_is_idempotent():
    a = normalize_source_url(Platform.INSTAGRAM, "https://instagram.com/acmehandle")
    b = normalize_source_url(Platform.INSTAGRAM, "https://instagram.com/acmehandle/")
    assert a.normalized_url == b.normalized_url


def test_instagram_rejects_post_url():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.INSTAGRAM, "https://www.instagram.com/p/Cabc123/")


def test_instagram_rejects_wrong_host():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.INSTAGRAM, "https://not-instagram.com/acmehandle/")


def test_tiktok_profile_url_normalizes():
    result = normalize_source_url(Platform.TIKTOK, "https://www.tiktok.com/@acmehandle")
    assert result.normalized_url == "https://www.tiktok.com/@acmehandle"
    assert result.external_id == "acmehandle"


def test_tiktok_rejects_missing_handle():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.TIKTOK, "https://www.tiktok.com/")


def test_tiktok_rejects_video_url_without_at_handle():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.TIKTOK, "https://www.tiktok.com/foryou")


def test_facebook_page_url_normalizes():
    result = normalize_source_url(Platform.FACEBOOK, "https://facebook.com/AcmePage")
    assert result.normalized_url == "https://www.facebook.com/AcmePage/"
    assert result.external_id == "AcmePage"


def test_facebook_profile_php_url_normalizes():
    result = normalize_source_url(
        Platform.FACEBOOK, "https://www.facebook.com/profile.php?id=123456789&ref=x"
    )
    assert result.normalized_url == "https://www.facebook.com/profile.php?id=123456789"
    assert result.external_id == "123456789"


def test_facebook_profile_php_without_id_rejected():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.FACEBOOK, "https://www.facebook.com/profile.php")


def test_facebook_rejects_unsupported_url_form():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.FACEBOOK, "https://www.facebook.com/watch")


def test_rejects_empty_url():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.INSTAGRAM, "")


def test_rejects_malformed_url_missing_scheme():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.INSTAGRAM, "not-a-url-at-all")


def test_rejects_unsupported_scheme():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.INSTAGRAM, "ftp://instagram.com/acmehandle/")


def test_rejects_missing_host():
    with pytest.raises(InvalidSourceURLError):
        normalize_source_url(Platform.INSTAGRAM, "https:///acmehandle/")
