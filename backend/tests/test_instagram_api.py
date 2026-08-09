"""API-level test for POST /api/v1/sources/{id}/ingest against Instagram.

Without configured credentials (the normal test environment), ingesting a
real Instagram source must return a controlled, honest error — never fake
video data.
"""
from fastapi.testclient import TestClient

from app.main import app


def test_ingest_instagram_source_without_credentials_returns_controlled_error(
    db_session,
) -> None:
    with TestClient(app) as client:
        partner_response = client.post("/api/v1/partners", json={"name": "IG API Test Partner"})
        partner_id = partner_response.json()["id"]

        source_response = client.post(
            f"/api/v1/partners/{partner_id}/sources",
            json={"platform": "instagram", "profile_url": "https://instagram.com/acmehandle"},
        )
        source_id = source_response.json()["id"]

        response = client.post(f"/api/v1/sources/{source_id}/ingest")

    # No INSTAGRAM_ACCESS_TOKEN/INSTAGRAM_BUSINESS_ACCOUNT_ID configured in
    # tests -> a controlled configuration error, never a fabricated summary.
    assert response.status_code == 500
    body = response.json()
    assert "detail" in body
    assert "not configured" in body["detail"].lower()
    # Confirms this is the real response schema when it does succeed
    # (exercised at the service layer in test_instagram_ingestion.py),
    # not a silently-different shape.
    assert set(body.keys()) == {"detail"}
