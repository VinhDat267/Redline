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
