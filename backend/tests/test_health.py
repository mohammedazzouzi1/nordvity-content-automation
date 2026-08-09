from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_db_check() -> None:
    with TestClient(app) as db_client:
        response = db_client.get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
