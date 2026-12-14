import logging

from fastapi.testclient import TestClient

from app.api.dependencies import get_db_session


def test_health_check_returns_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"data": {"status": "ok", "service": "redline-backend"}}


def test_readiness_check_returns_ready_when_database_is_available(client):
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"data": {"status": "ready"}}


def test_readiness_check_returns_503_and_logs_exception_when_database_fails(app, caplog):
    class FailingSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("database connection lost")

    def override_failing_db_session():
        yield FailingSession()

    previous_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = override_failing_db_session
    try:
        with caplog.at_level(logging.ERROR, logger="app.api.routes.health"):
            response = TestClient(app).get("/ready")
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_override

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is unavailable"}
    assert "database connection lost" not in response.text
    assert any(
        record.levelno == logging.ERROR and record.exc_info is not None
        for record in caplog.records
    )
    assert "database connection lost" in caplog.text


def test_production_disables_docs_and_redoc_but_keeps_openapi_json(monkeypatch):
    from app.core.config import settings
    from app.main import create_app

    dev_client = TestClient(create_app(start_ai_worker=False))
    assert dev_client.get("/docs").status_code == 200
    assert dev_client.get("/redoc").status_code == 200
    assert dev_client.get("/openapi.json").status_code == 200

    monkeypatch.setattr(settings, "environment", "production", raising=False)
    prod_client = TestClient(create_app(start_ai_worker=False))
    assert prod_client.get("/docs").status_code == 404
    assert prod_client.get("/redoc").status_code == 404
    openapi_res = prod_client.get("/openapi.json")
    assert openapi_res.status_code == 200
    assert "openapi" in openapi_res.json()
