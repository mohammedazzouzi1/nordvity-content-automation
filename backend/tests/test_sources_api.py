"""API-level tests for source management and ingestion endpoints."""
import uuid

from fastapi.testclient import TestClient

from app.main import app


def _create_partner(client: TestClient) -> str:
    response = client.post("/api/v1/partners", json={"name": "API Test Partner"})
    assert response.status_code == 201
    return response.json()["id"]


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


def test_ingest_active_source_returns_501_not_implemented(db_session) -> None:
    """No real TikTok integration exists yet, so ingestion must return a
    clear, controlled response rather than fake data. (Instagram now has a
    real integration — see test_instagram_api.py.)"""
    with TestClient(app) as client:
        partner_id = _create_partner(client)
        create_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "tiktok", "profile_url": "https://www.tiktok.com/@acme"},
        )
        source_id = create_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")
    assert response.status_code == 501
