"""API-level tests for source management and ingestion endpoints."""
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.services import ingestion_service
from app.workers.celery_app import celery_app


def _create_partner(client: TestClient) -> str:
    response = client.post("/api/v1/partners", json={"name": "API Test Partner"})
    assert response.status_code == 201
    return response.json()["id"]


def _patch_send_task(monkeypatch) -> dict:
    """No real broker/worker in tests: capture what would have been
    enqueued instead of actually reaching Redis, same pattern
    test_videos_api.py uses for the download endpoint."""
    enqueued: dict = {}
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: enqueued.update(kwargs))
    return enqueued


def test_create_source_normalizes_url_and_derives_external_id(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={
                "platform": "instagram",
                "profile_url": "https://instagram.com/acmehandle/?utm_source=x",
            },
        )
    assert response.status_code == 201
    body = response.json()
    assert body["profile_url"] == "https://www.instagram.com/acmehandle/"
    assert body["external_id"] == "acmehandle"


def test_create_source_invalid_platform_returns_422(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "youtube", "profile_url": "https://youtube.com/@acme"},
        )
    assert response.status_code == 422


def test_create_source_invalid_url_returns_422(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "not-a-url"},
        )
    assert response.status_code == 422


def test_create_source_for_unknown_partner_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/partners/{uuid.uuid4()}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
    assert response.status_code == 404


def test_list_sources_for_partner(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/a"},
        )
        client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "tiktok", "profile_url": "https://www.tiktok.com/@b"},
        )
        response = client.get(f"/api/v1/partners/{partner_id}/sources")
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_get_source_by_id(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "facebook", "profile_url": "https://facebook.com/AcmePage"},
        )
        source_id = create_response.json()["id"]

        get_response = client.get(f"/api/v1/sources/{source_id}")
    assert get_response.status_code == 200
    assert get_response.json()["id"] == source_id


def test_get_unknown_source_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/sources/{uuid.uuid4()}")
    assert response.status_code == 404


def test_patch_source_deactivate(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
        source_id = create_response.json()["id"]

        patch_response = client.patch(
            f"/api/v1/sources/{source_id}", json={"is_active": False}
        )
    assert patch_response.status_code == 200
    assert patch_response.json()["is_active"] is False


def test_patch_source_invalid_url_returns_422(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
        source_id = create_response.json()["id"]

        patch_response = client.patch(
            f"/api/v1/sources/{source_id}", json={"profile_url": "not-a-url"}
        )
    assert patch_response.status_code == 422


def test_ingest_unknown_source_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(f"/api/v1/sources/{uuid.uuid4()}/ingest")
    assert response.status_code == 404


def test_ingest_inactive_source_returns_409(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
        source_id = create_response.json()["id"]
        client.patch(f"/api/v1/sources/{source_id}", json={"is_active": False})

        response = client.post(f"/api/v1/sources/{source_id}/ingest")
    assert response.status_code == 409


def test_ingest_active_source_queues_job_and_returns_202(db_session, monkeypatch) -> None:
    enqueued = _patch_send_task(monkeypatch)

    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
        source_id = create_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")

    assert response.status_code == 202
    body = response.json()
    assert body["source_id"] == source_id
    assert body["status"] == "pending"
    assert enqueued["source_id"] == source_id
    assert enqueued["job_id"] == body["id"]


async def test_ingest_active_source_job_surfaces_501_when_worker_runs(db_session, monkeypatch) -> None:
    """No real TikTok integration exists yet, so the ingestion job must
    surface a clear, controlled failure rather than fake data -- only
    observable once the worker actually runs the job now that ingestion is
    async (see test_ingestion.py for the direct execute_ingestion coverage
    of this error mapping)."""
    enqueued = _patch_send_task(monkeypatch)

    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "tiktok", "profile_url": "https://www.tiktok.com/@acme"},
        )
        source_id = create_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")
        assert response.status_code == 202

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.execute_ingestion(
            db_session, uuid.UUID(enqueued["source_id"]), uuid.UUID(enqueued["job_id"])
        )
    assert exc_info.value.status_code == 501


def test_ingest_short_circuits_when_already_in_flight(db_session, monkeypatch) -> None:
    enqueued = _patch_send_task(monkeypatch)

    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
        source_id = create_response.json()["id"]

        first_response = client.post(f"/api/v1/sources/{source_id}/ingest")
        assert first_response.status_code == 202
        first_job_id = first_response.json()["id"]

        # Second call before the (fake) worker has finished the first job
        # must not enqueue a duplicate.
        enqueued.clear()
        second_response = client.post(f"/api/v1/sources/{source_id}/ingest")

        jobs_response = client.get(f"/api/v1/sources/{source_id}/ingestion-jobs")

    assert second_response.status_code == 202
    assert second_response.json()["id"] == first_job_id
    assert enqueued == {}  # send_task was not called a second time
    assert len(jobs_response.json()) == 1


def test_list_source_ingestion_jobs_empty_before_any_ingest(db_session) -> None:
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
        source_id = create_response.json()["id"]

        response = client.get(f"/api/v1/sources/{source_id}/ingestion-jobs")

    assert response.status_code == 200
    assert response.json() == []


def test_list_source_ingestion_jobs_unknown_source_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/sources/{uuid.uuid4()}/ingestion-jobs")
    assert response.status_code == 404
