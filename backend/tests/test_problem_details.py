import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from baraza.config import get_settings
from baraza.main import create_app


@pytest.mark.parametrize("status_code", [403, 404, 409, 422])
def test_http_errors_use_problem_details(status_code):
    app = create_app()

    @app.get("/failure")
    async def failure():
        raise HTTPException(status_code=status_code, detail="Public detail")

    with TestClient(app) as client:
        response = client.get("/failure")
    assert response.status_code == status_code
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["status"] == status_code
    assert response.json()["detail"] == "Public detail"


def test_request_validation_omits_rejected_input():
    app = create_app()

    @app.get("/validation")
    async def validation(count: int):
        return count

    with TestClient(app) as client:
        response = client.get("/validation", params={"count": "private-input"})
    assert response.status_code == 422
    assert response.json()["errors"][0]["loc"] == ["query", "count"]
    assert "private-input" not in response.text


def test_internal_error_does_not_expose_the_exception_in_production(monkeypatch):
    monkeypatch.setenv("BARAZA_ENV", "production")
    monkeypatch.setenv("BARAZA_AUTH_ENABLED", "true")
    monkeypatch.setenv("BARAZA_SECRET_KEY", "test-signing-secret-never-used-outside-tests")
    monkeypatch.setenv(
        "BARAZA_DATABASE_URL", "postgresql+asyncpg://test:test-secret-123@localhost/db"
    )
    monkeypatch.setenv("BARAZA_LLM_API_KEY", "fictional-llm-key-for-test")
    get_settings.cache_clear()
    app = create_app()

    @app.get("/failure")
    async def failure():
        raise RuntimeError("SELECT confidential_data")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/failure")
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert "confidential_data" not in response.text
    assert "X-Request-ID" in response.headers


def test_production_startup_refuses_default_secrets(monkeypatch):
    monkeypatch.setenv("BARAZA_ENV", "production")
    monkeypatch.setenv("BARAZA_AUTH_ENABLED", "true")
    monkeypatch.setenv("BARAZA_SECRET_KEY", "")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="BARAZA_SECRET_KEY"), TestClient(create_app()):
        pass
