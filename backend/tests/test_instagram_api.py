"""API-level tests for POST /api/v1/sources/{id}/ingest against Instagram.

Discovery now uses web scraping and needs no credentials, but a full
TestClient run goes through the real registry with no way to inject a
provider — so the scraping client's HTTP transport is monkeypatched at the
module level for these tests. No test here (or anywhere in the suite)
makes a real request to Instagram.

Ingestion is async (Milestone 9): the POST only enqueues (202); no real
broker/worker in tests, so `celery_app.send_task` is monkeypatched, and the
worker's actual work is simulated by calling `execute_ingestion` directly
afterward, matching test_sources_api.py's established pattern.
"""
import json
import uuid

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.providers.social.instagram_scraping_client as scraping_client_module
from app.main import app
from app.services import ingestion_service
from app.workers.celery_app import celery_app


def _patch_send_task(monkeypatch) -> dict:
    enqueued: dict = {}
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: enqueued.update(kwargs))
    return enqueued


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


async def test_ingest_instagram_source_discovers_videos_via_scraping(db_session, monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=_profile_html(
                "acmehandle", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}]
            ),
        )

    _patch_scraping_transport(monkeypatch, handler)
    enqueued = _patch_send_task(monkeypatch)

    with TestClient(app) as client:
        partner_response = client.post("/api/v1/partners", json={"name": "IG API Test Partner"})
        partner_id = partner_response.json()["id"]

        source_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acmehandle"},
        )
        source_id = source_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")

    assert response.status_code == 202
    assert response.json()["status"] == "pending"

    summary = await ingestion_service.execute_ingestion(
        db_session, uuid.UUID(enqueued["source_id"]), uuid.UUID(enqueued["job_id"])
    )
    assert summary.created == 1
    assert summary.discovered == 1


async def test_ingest_instagram_source_scrape_failure_returns_controlled_error(
    db_session, monkeypatch
) -> None:
    """When Instagram cannot be scraped (network failure/block), the
    ingestion job must fail with a controlled, honest error — never fake
    video data. Only observable once the worker actually runs the job."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _patch_scraping_transport(monkeypatch, handler)
    enqueued = _patch_send_task(monkeypatch)

    with TestClient(app) as client:
        partner_response = client.post("/api/v1/partners", json={"name": "IG API Test Partner 2"})
        partner_id = partner_response.json()["id"]

        source_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acmehandle2"},
        )
        source_id = source_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")

    assert response.status_code == 202

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.execute_ingestion(
            db_session, uuid.UUID(enqueued["source_id"]), uuid.UUID(enqueued["job_id"])
        )
    assert exc_info.value.status_code == 503
