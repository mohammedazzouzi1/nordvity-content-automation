"""API-level tests for POST /api/v1/videos/{id}/download.

Follows the same full-TestClient-run pattern as test_instagram_api.py: the
scraping client's and download service's HTTP transports are monkeypatched
at the module level, and STORAGE_PATH is redirected at tmp_path, so no test
here touches real Instagram or the repo's real storage/ directory.
"""
import json
import uuid

import httpx
from fastapi.testclient import TestClient

import app.providers.social.instagram_scraping_client as scraping_client_module
import app.services.download_service as download_service_module
from app.core.config import get_settings
from app.main import app
from app.repositories import video_repository

PERMALINK = "https://www.instagram.com/p/p1/"
CDN_URL = "https://cdn.example.com/video.mp4"
VIDEO_BYTES = b"fake video file bytes"


def _profile_html(username: str, media_nodes: list[dict]) -> str:
    shared_data = {
        "entry_data": {
            "ProfilePage": [
                {
                    "graphql": {
                        "user": {
                            "username": username,
                            "is_private": False,
                            "edge_owner_to_timeline_media": {
                                "edges": [{"node": node} for node in media_nodes]
                            },
                        }
                    }
                }
            ]
        }
    }
    return f"<html><body><script>window._sharedData = {json.dumps(shared_data)};</script></body></html>"


def _post_page_html(*, video_url: str | None) -> str:
    shortcode_media: dict = {"is_video": video_url is not None}
    if video_url is not None:
        shortcode_media["video_url"] = video_url
    shared_data = {"entry_data": {"PostPage": [{"graphql": {"shortcode_media": shortcode_media}}]}}
    return f"<html><body><script>window._sharedData = {json.dumps(shared_data)};</script></body></html>"


def _patch_transport(monkeypatch, handler) -> None:
    real_async_client = httpx.AsyncClient

    def fake_async_client(*args, **kwargs):
        return real_async_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(scraping_client_module.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(download_service_module.httpx, "AsyncClient", fake_async_client)


def _patch_storage_path(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    get_settings.cache_clear()


async def test_download_video_via_api_stores_file_and_returns_video(
    db_session, monkeypatch, tmp_path
) -> None:
    _patch_storage_path(monkeypatch, tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://www.instagram.com/acmehandle/":
            return httpx.Response(
                200,
                text=_profile_html(
                    "acmehandle", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}]
                ),
            )
        if url == PERMALINK:
            return httpx.Response(200, text=_post_page_html(video_url=CDN_URL))
        if url == CDN_URL:
            return httpx.Response(200, content=VIDEO_BYTES, headers={"content-type": "video/mp4"})
        raise AssertionError(f"unexpected request to {url}")

    _patch_transport(monkeypatch, handler)

    try:
        with TestClient(app) as client:
            partner_id = client.post(
                "/api/v1/partners", json={"name": "Video Download API Test Partner"}
            ).json()["id"]
            source_id = client.post(
                f"/api/v1/partners/{partner_id}/sources",
                json={"platform": "instagram", "profile_url": "https://instagram.com/acmehandle"},
            ).json()["id"]
            ingest_response = client.post(f"/api/v1/sources/{source_id}/ingest")
            assert ingest_response.status_code == 200
            assert ingest_response.json()["created"] == 1

            video = await video_repository.get_by_source_and_external_id(
                db_session, uuid.UUID(source_id), "1"
            )
            assert video is not None

            response = client.post(f"/api/v1/videos/{video.id}/download")
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "downloaded"
    assert body["local_path"] is not None
    assert body["checksum"] is not None
    assert body["file_size_bytes"] == len(VIDEO_BYTES)


def test_download_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{uuid.uuid4()}/download")
    assert response.status_code == 404
