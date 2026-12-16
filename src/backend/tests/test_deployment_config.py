import pytest
from pydantic import ValidationError

from app.core.config import BACKEND_ROOT, Settings

REPO_ROOT = BACKEND_ROOT.parents[1]


@pytest.mark.parametrize("environment", ["", "   "])
def test_blank_environment_fails_closed(environment):
    with pytest.raises(ValidationError, match="REDLINE_ENVIRONMENT must not be blank"):
        Settings(_env_file=None, environment=environment)


def test_non_local_environment_names_fail_closed_with_default_secret():
    for env_name in ("uat", "heroku"):
        with pytest.raises(ValidationError, match="REDLINE_AUTH_SECRET"):
            Settings(_env_file=None, environment=env_name)


def test_mismatched_rag_embedding_dimensions_raises_validation_error():
    with pytest.raises(ValidationError, match="3072"):
        Settings(_env_file=None, rag_embedding_dimensions=1536)


def test_demo_seed_is_enabled_defaults_to_local_environments_only():
    fake_prod_db_url = "postgresql+psycopg://fake_user:fake-pass@db.example.test:5432/redline"
    local_settings = Settings(_env_file=None, environment="local")
    test_settings = Settings(_env_file=None, environment="test")
    prod_settings = Settings(
        _env_file=None,
        environment="production",
        database_url=fake_prod_db_url,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
    )
    prod_override = Settings(
        _env_file=None,
        environment="production",
        database_url=fake_prod_db_url,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
        demo_seed_enabled=True,
    )
    local_disabled = Settings(_env_file=None, environment="local", demo_seed_enabled=False)

    assert local_settings.trusted_proxy_hops == 0
    assert local_settings.demo_seed_is_enabled is True
    assert test_settings.demo_seed_is_enabled is True
    assert prod_settings.demo_seed_is_enabled is False
    assert prod_override.demo_seed_is_enabled is True
    assert local_disabled.demo_seed_is_enabled is False


def test_backend_dockerfile_documents_database_backed_auth_rate_limit_worker_scaling():
    dockerfile = (BACKEND_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "--workers ${WEB_CONCURRENCY:-1}" in dockerfile
    assert "Auth rate limits are stored in the database" in dockerfile
    assert "Auth rate limits are in-memory" not in dockerfile


def test_docker_compose_runs_full_local_stack():
    compose = (REPO_ROOT / "compose.yml").read_text(encoding="utf-8")
    frontend_dockerfile = (REPO_ROOT / "src" / "frontend" / "Dockerfile").read_text(encoding="utf-8")

    assert "postgres:" in compose
    assert "backend:" in compose
    assert "frontend:" in compose
    assert "target: backend" in compose
    assert "target: frontend" in compose
    assert "REDLINE_DATABASE_URL=postgresql+psycopg://redline:redline@postgres:5432/redline" in compose
    assert '"8000:8000"' in compose
    assert '"5173:5173"' in compose
    assert '"dev", "--", "--host", "0.0.0.0"' in frontend_dockerfile


def test_heroku_yml_declares_release_phase_running_alembic_upgrade():
    heroku_yml = (BACKEND_ROOT / "heroku.yml").read_text(encoding="utf-8")

    assert "release:" in heroku_yml
    assert "image: web" in heroku_yml
    assert "alembic upgrade head" in heroku_yml


def test_backend_dockerfile_cmd_defers_migrations_to_release_phase():
    dockerfile = (BACKEND_ROOT / "Dockerfile").read_text(encoding="utf-8")
    cmd_lines = [line for line in dockerfile.splitlines() if line.strip().startswith("CMD ")]

    assert len(cmd_lines) == 1
    assert "alembic upgrade head" not in cmd_lines[0]
    assert "alembic upgrade head &&" not in dockerfile
    assert "gunicorn app.main:app" in cmd_lines[0]
    assert "--workers ${WEB_CONCURRENCY:-1}" in dockerfile
    assert "Auth rate limits are stored in the database" in dockerfile


def test_compose_backend_service_runs_alembic_before_gunicorn():
    compose = (REPO_ROOT / "compose.yml").read_text(encoding="utf-8")
    backend_section = compose.split("  backend:", 1)[1].split("  frontend:", 1)[0]

    assert "command:" in backend_section
    assert "alembic upgrade head" in backend_section
    assert "gunicorn" in backend_section
    assert backend_section.index("alembic upgrade head") < backend_section.index("gunicorn")


def test_backend_dockerfile_runs_as_non_root_and_does_not_reinstall_gunicorn():
    dockerfile = (BACKEND_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "useradd" in dockerfile
    assert "--uid 10001" in dockerfile
    assert "chown" in dockerfile
    assert "/app" in dockerfile
    user_lines = [line.strip() for line in dockerfile.splitlines() if line.strip().startswith("USER ")]
    assert len(user_lines) == 1
    assert user_lines[0] != "USER root"
    assert "pip install --no-cache-dir gunicorn" not in dockerfile


def test_vercel_headers_allow_google_identity_popup_and_fedcm():
    import json

    vercel_config = json.loads((REPO_ROOT / "src" / "frontend" / "vercel.json").read_text(encoding="utf-8"))
    header_map = {
        entry["key"].lower(): entry["value"]
        for rule in vercel_config.get("headers", [])
        for entry in rule.get("headers", [])
    }

    assert header_map.get("cross-origin-opener-policy") == "same-origin-allow-popups"
    assert 'identity-credentials-get=(self "https://accounts.google.com")' in header_map.get("permissions-policy", "")
    assert header_map.get("referrer-policy") in {"strict-origin-when-cross-origin", "no-referrer-when-downgrade"}
    csp = header_map.get("content-security-policy", "")
    assert "script-src 'none'" not in csp
    assert "frame-src 'none'" not in csp


def test_compose_does_not_clobber_google_client_id_from_env_files():
    compose = (REPO_ROOT / "compose.yml").read_text(encoding="utf-8")
    backend_section = compose.split("  backend:", 1)[1].split("  frontend:", 1)[0]
    frontend_section = compose.split("  frontend:", 1)[1].split("volumes:", 1)[0]

    assert "./src/backend/.env" in backend_section
    assert "./src/frontend/.env" in frontend_section
    assert "REDLINE_GOOGLE_CLIENT_ID" not in backend_section
    assert "VITE_GOOGLE_CLIENT_ID" not in frontend_section


def test_google_client_id_setting_strips_whitespace_and_surrounding_quotes():
    assert (
        Settings(_env_file=None, google_client_id="  client-123.apps.googleusercontent.com \n").google_client_id
        == "client-123.apps.googleusercontent.com"
    )
    assert (
        Settings(_env_file=None, google_client_id=' "quoted-client.apps.googleusercontent.com" ').google_client_id
        == "quoted-client.apps.googleusercontent.com"
    )
    assert (
        Settings(_env_file=None, google_client_id="'single-quoted.apps.googleusercontent.com'").google_client_id
        == "single-quoted.apps.googleusercontent.com"
    )
    assert Settings(_env_file=None, google_client_id="   ").google_client_id is None
    assert Settings(_env_file=None, google_client_id='""').google_client_id is None
