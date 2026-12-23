from fastapi.testclient import TestClient

from baraza.main import app, create_app


def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_ready_returns_503_when_postgres_is_unreachable(monkeypatch) -> None:
    monkeypatch.setenv("BARAZA_DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:1/test")
    with TestClient(create_app()) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "unavailable"
