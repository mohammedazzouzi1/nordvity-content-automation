"""API-level tests for the minimal partner/source verification endpoints."""
from fastapi.testclient import TestClient

from app.main import app


def test_create_list_get_partner_and_source(db_session) -> None:
    with TestClient(app) as client:
        create_response = client.post(
            "/api/v1/partners", json={"name": "Acme", "description": "test partner"}
        )
        assert create_response.status_code == 201
        partner_id = create_response.json()["id"]

        list_response = client.get("/api/v1/partners")
        assert list_response.status_code == 200
        assert any(p["id"] == partner_id for p in list_response.json())

        get_response = client.get(f"/api/v1/partners/{partner_id}")
        assert get_response.status_code == 200
        assert get_response.json()["sources"] == []

        source_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acme"},
        )
        assert source_response.status_code == 201
        assert source_response.json()["partner_id"] == partner_id

        get_with_source = client.get(f"/api/v1/partners/{partner_id}")
        assert len(get_with_source.json()["sources"]) == 1


def test_get_unknown_partner_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/partners/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_create_source_for_unknown_partner_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/partners/00000000-0000-0000-0000-000000000000/sources",
            json={"platform": "tiktok", "profile_url": "https://tiktok.com/@ghost"},
        )
    assert response.status_code == 404
