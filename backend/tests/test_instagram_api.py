"""API-level tests for POST /api/v1/sources/{id}/ingest against Instagram.

Discovery now uses web scraping and needs no credentials, but a full
TestClient run goes through the real registry with no way to inject a
provider — so the scraping client's HTTP transport is monkeypatched at the
module level for these tests. No test here (or anywhere in the suite)
makes a real request to Instagram.
"""
import json

import httpx
from fastapi.testclient import TestClient

import app.providers.social.instagram_scraping_client as scraping_client_module
from app.main import app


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


def _patch_scraping_transport(monkeypatch, handler) -> None:
    real_async_client = httpx.AsyncClient

    def fake_async_client(*args, **kwargs):
        return real_async_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(scraping_client_module.httpx, "AsyncClient", fake_async_client)


def test_ingest_instagram_source_discovers_videos_via_scraping(db_session, monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=_profile_html(
                "acmehandle", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}]
            ),
        )

    _patch_scraping_transport(monkeypatch, handler)

    with TestClient(app) as client:
        partner_response = client.post("/api/v1/partners", json={"name": "IG API Test Partner"})
        partner_id = partner_response.json()["id"]

        source_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acmehandle"},
        )
        source_id = source_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")

    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 1
    assert body["discovered"] == 1


def test_ingest_instagram_source_scrape_failure_returns_controlled_error(
    db_session, monkeypatch
) -> None:
    """When Instagram cannot be scraped (network failure/block), ingestion
    must return a controlled, honest error — never fake video data."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _patch_scraping_transport(monkeypatch, handler)

    with TestClient(app) as client:
        partner_response = client.post("/api/v1/partners", json={"name": "IG API Test Partner 2"})
        partner_id = partner_response.json()["id"]

        source_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acmehandle2"},
        )
        source_id = source_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")

    assert response.status_code == 503
    body = response.json()
    # Confirms this is the real error response schema, not a silently
    # different shape or a fabricated summary.
    assert set(body.keys()) == {"detail"}
