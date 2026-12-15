from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import BACKEND_ROOT, DEFAULT_AUTH_SECRET, DEFAULT_DATABASE_URL, Settings
from app.core.vector_config import EMBEDDING_DIMENSIONS
from app.models import DocumentBlock

FAKE_PROD_DATABASE_URL = "postgresql+psycopg://fake_user:fake-pass@db.example.test:5432/redline"


def test_settings_env_file_is_backend_local_file():
    env_file = Settings.model_config["env_file"]

    assert Path(env_file).is_absolute()
    assert Path(env_file) == BACKEND_ROOT / ".env"


def test_relative_uploads_dir_resolves_under_backend_root():
    settings = Settings(uploads_dir="uploads")

    assert Path(settings.uploads_dir) == BACKEND_ROOT / "uploads"


def test_default_database_url_targets_local_postgres_pgvector_runtime():
    settings = Settings()

    assert DEFAULT_DATABASE_URL.startswith("postgresql+psycopg://")
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.is_sqlite is False


def test_default_auth_secret_is_allowed_for_local_development():
    settings = Settings(_env_file=None, environment="local", auth_secret=DEFAULT_AUTH_SECRET)

    assert settings.auth_secret == DEFAULT_AUTH_SECRET


def test_production_rejects_default_auth_secret():
    with pytest.raises(ValidationError, match="REDLINE_AUTH_SECRET"):
        Settings(_env_file=None, environment="production", auth_secret=DEFAULT_AUTH_SECRET)


@pytest.mark.parametrize("platform_marker", ["DYNO", "RENDER", "FLY_APP_NAME", "RAILWAY_ENVIRONMENT_NAME", "K_SERVICE"])
@pytest.mark.parametrize("environment", ["local", "test"])
def test_local_environment_is_rejected_on_hosting_platform(monkeypatch, platform_marker, environment):
    monkeypatch.setenv(platform_marker, "web.1")

    with pytest.raises(ValidationError, match=f"{platform_marker} is set"):
        Settings(_env_file=None, environment=environment)


def test_default_environment_is_rejected_on_heroku(monkeypatch):
    monkeypatch.delenv("REDLINE_ENVIRONMENT", raising=False)
    monkeypatch.setenv("DYNO", "web.1")

    with pytest.raises(ValidationError, match="REDLINE_ENVIRONMENT=local is only for local development"):
        Settings(_env_file=None)


def test_blank_platform_marker_does_not_count_as_hosting_platform(monkeypatch):
    monkeypatch.setenv("DYNO", "  ")

    assert Settings(_env_file=None, environment="local").environment == "local"


def test_production_environment_is_allowed_on_heroku(monkeypatch):
    monkeypatch.setenv("DYNO", "release.1234")

    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=FAKE_PROD_DATABASE_URL,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
    )

    assert settings.environment == "production"


def test_production_accepts_strong_auth_secret():
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=FAKE_PROD_DATABASE_URL,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
    )

    assert settings.auth_secret == "prod-secret-32-bytes-minimum-value"


def test_auth_cookie_settings_are_normalized_and_secure_for_deploy():
    production_settings = Settings(
        _env_file=None,
        environment="production",
        database_url=FAKE_PROD_DATABASE_URL,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
        auth_cookie_samesite="Strict",
    )
    local_settings = Settings(_env_file=None, environment="local")

    assert production_settings.auth_cookie_secure_enabled is True
    assert production_settings.auth_cookie_samesite == "strict"
    assert local_settings.auth_cookie_secure_enabled is False


def test_invalid_auth_cookie_samesite_is_rejected():
    with pytest.raises(ValidationError, match="REDLINE_AUTH_COOKIE_SAMESITE"):
        Settings(_env_file=None, auth_cookie_samesite="invalid")


def test_invalid_upload_storage_backend_is_rejected():
    with pytest.raises(ValidationError, match="REDLINE_UPLOAD_STORAGE_BACKEND"):
        Settings(_env_file=None, upload_storage_backend="s3")


def test_production_rejects_default_local_upload_storage():
    with pytest.raises(ValidationError, match="REDLINE_UPLOAD_STORAGE_BACKEND"):
        Settings(
            _env_file=None,
            environment="production",
            auth_secret="prod-secret-32-bytes-minimum-value",
            cors_origins=("https://redline-production.vercel.app",),
        )


def test_production_accepts_persistent_local_upload_storage():
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=FAKE_PROD_DATABASE_URL,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
    )

    assert settings.upload_storage_backend == "persistent-local"


def test_object_upload_storage_requires_bucket_and_credentials():
    with pytest.raises(ValidationError, match="REDLINE_OBJECT_STORAGE_BUCKET"):
        Settings(_env_file=None, upload_storage_backend="object")

    with pytest.raises(ValidationError, match="REDLINE_OBJECT_STORAGE_ACCESS_KEY_ID"):
        Settings(
            _env_file=None,
            upload_storage_backend="object",
            object_storage_bucket="redline-uploads",
        )


def test_production_accepts_object_upload_storage():
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=FAKE_PROD_DATABASE_URL,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="object",
        object_storage_bucket="redline-uploads",
        object_storage_access_key_id="storage-access-key",
        object_storage_secret_access_key="storage-secret-key",
        object_storage_public_base_url="https://cdn.example.test/redline/",
    )

    assert settings.upload_storage_backend == "object"
    assert settings.object_storage_public_base_url == "https://cdn.example.test/redline"


def test_production_accepts_explicit_ephemeral_demo_upload_storage():
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=FAKE_PROD_DATABASE_URL,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="ephemeral-demo",
    )

    assert settings.upload_storage_backend == "ephemeral-demo"


def test_cors_origins_accept_comma_separated_env(monkeypatch):
    monkeypatch.setenv(
        "REDLINE_CORS_ORIGINS",
        "https://redline-production.vercel.app, https://redline-preview.vercel.app",
    )

    settings = Settings(_env_file=None)

    assert settings.cors_origins == (
        "https://redline-production.vercel.app",
        "https://redline-preview.vercel.app",
    )


def test_production_cors_requires_exact_https_origin_allowlist():
    with pytest.raises(ValidationError, match="REDLINE_CORS_ORIGINS"):
        Settings(
            _env_file=None,
            environment="production",
            auth_secret="prod-secret-32-bytes-minimum-value",
        )


def test_production_cors_clears_local_development_regex():
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=FAKE_PROD_DATABASE_URL,
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
    )

    assert settings.cors_origin_regex is None


def test_production_cors_rejects_wildcard_origin_regex():
    with pytest.raises(ValidationError, match="REDLINE_CORS_ORIGIN_REGEX"):
        Settings(
            _env_file=None,
            environment="production",
            auth_secret="prod-secret-32-bytes-minimum-value",
            cors_origins=("https://redline-production.vercel.app",),
            upload_storage_backend="persistent-local",
            cors_origin_regex=r"https://.*\.vercel\.app$",
        )


def test_auth_rate_limit_settings_are_configurable(monkeypatch):
    monkeypatch.setenv("REDLINE_AUTH_RATE_LIMIT_WINDOW_SECONDS", "120")
    monkeypatch.setenv("REDLINE_AUTH_REGISTER_RATE_LIMIT_MAX_ATTEMPTS", "2")
    monkeypatch.setenv("REDLINE_AUTH_LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("REDLINE_AUTH_PASSWORD_CHANGE_RATE_LIMIT_MAX_ATTEMPTS", "4")
    monkeypatch.setenv("REDLINE_AUTH_GOOGLE_RATE_LIMIT_MAX_ATTEMPTS", "8")
    monkeypatch.setenv("REDLINE_AUTH_AVATAR_UPLOAD_RATE_LIMIT_MAX_ATTEMPTS", "9")

    settings = Settings(_env_file=None)

    assert settings.auth_rate_limit_window_seconds == 120
    assert settings.auth_register_rate_limit_max_attempts == 2
    assert settings.auth_login_rate_limit_max_attempts == 3
    assert settings.auth_password_change_rate_limit_max_attempts == 4
    assert settings.auth_google_rate_limit_max_attempts == 8
    assert settings.auth_avatar_upload_rate_limit_max_attempts == 9


def test_embedding_vector_column_exposes_pgvector_distance_operator():
    expression = DocumentBlock.embedding_vector.cosine_distance([0.0] * EMBEDDING_DIMENSIONS)

    assert expression is not None


def test_embedding_dimension_matches_gemini_embedding_runtime():
    assert EMBEDDING_DIMENSIONS == 3072


def _clear_database_url_env(monkeypatch) -> None:
    monkeypatch.delenv("REDLINE_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)


def test_database_url_precedence_only_redline_env(monkeypatch):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("REDLINE_DATABASE_URL", "postgresql+psycopg://fake_user:fake-pass@redline.example.test:5432/app")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://fake_user:fake-pass@redline.example.test:5432/app"


def test_database_url_precedence_only_database_url_env(monkeypatch):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://fake_user:fake-pass@heroku.example.test:5432/app")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://fake_user:fake-pass@heroku.example.test:5432/app"


def test_database_url_precedence_redline_beats_database_url_env(monkeypatch):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("REDLINE_DATABASE_URL", "postgresql+psycopg://fake_user:fake-pass@redline.example.test:5432/app")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://fake_user:fake-pass@heroku.example.test:5432/app")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://fake_user:fake-pass@redline.example.test:5432/app"


def test_database_url_precedence_neither_uses_default(monkeypatch):
    _clear_database_url_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.database_url == DEFAULT_DATABASE_URL


def test_database_url_precedence_explicit_kwarg_beats_both_env_vars(monkeypatch):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("REDLINE_DATABASE_URL", "postgresql+psycopg://fake_user:fake-pass@redline.example.test:5432/app")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://fake_user:fake-pass@heroku.example.test:5432/app")

    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://fake_user:fake-pass@kwarg.example.test:5432/app",
    )

    assert settings.database_url == "postgresql+psycopg://fake_user:fake-pass@kwarg.example.test:5432/app"


def test_database_url_assignment_keeps_working(monkeypatch):
    _clear_database_url_env(monkeypatch)
    settings = Settings(_env_file=None)

    settings.database_url = "sqlite:///tmp/redline-assign.db"

    assert settings.database_url == "sqlite:///tmp/redline-assign.db"
    assert settings.is_sqlite is True


def test_database_url_dotenv_precedence_and_env_override(monkeypatch, tmp_path: Path):
    _clear_database_url_env(monkeypatch)
    env_file = tmp_path / ".env"

    env_file.write_text(
        "DATABASE_URL=postgres://fake_user:fake-pass@dotenv-heroku.example.test:5432/app?sslmode=require\n",
        encoding="utf-8",
    )
    only_fallback = Settings(_env_file=env_file)
    assert only_fallback.database_url == (
        "postgresql+psycopg://fake_user:fake-pass@dotenv-heroku.example.test:5432/app?sslmode=require"
    )

    env_file.write_text(
        "REDLINE_DATABASE_URL=postgresql://fake_user:fake-pass@dotenv-redline.example.test:5432/app\n"
        "DATABASE_URL=postgres://fake_user:fake-pass@dotenv-heroku.example.test:5432/app\n",
        encoding="utf-8",
    )
    both_dotenv = Settings(_env_file=env_file)
    assert both_dotenv.database_url == "postgresql+psycopg://fake_user:fake-pass@dotenv-redline.example.test:5432/app"

    monkeypatch.setenv("DATABASE_URL", "postgres://fake_user:fake-pass@proc-heroku.example.test:5432/app")
    env_over_dotenv = Settings(_env_file=env_file)
    assert env_over_dotenv.database_url == "postgresql+psycopg://fake_user:fake-pass@proc-heroku.example.test:5432/app"


@pytest.mark.parametrize("raw_scheme", ["postgres://", "postgresql://"])
@pytest.mark.parametrize("source", ["REDLINE_DATABASE_URL", "DATABASE_URL", "kwarg", "dotenv"])
def test_database_url_normalizes_postgres_schemes_from_every_source(
    monkeypatch, tmp_path: Path, raw_scheme: str, source: str
):
    _clear_database_url_env(monkeypatch)
    suffix = "fake_user:p%40ss%25word@db.example.test:5432/redline?sslmode=require"
    raw_url = f"  {raw_scheme}{suffix}\n"
    expected_url = f"postgresql+psycopg://{suffix}"

    if source in {"REDLINE_DATABASE_URL", "DATABASE_URL"}:
        monkeypatch.setenv(source, raw_url)
        settings = Settings(_env_file=None)
    elif source == "kwarg":
        settings = Settings(_env_file=None, database_url=raw_url)
    else:
        env_file = tmp_path / ".env"
        env_file.write_text(f'DATABASE_URL="{raw_scheme}{suffix}  "\n', encoding="utf-8")
        settings = Settings(_env_file=env_file)

    assert settings.database_url == expected_url
    parsed = make_url(settings.database_url)
    assert parsed.drivername == "postgresql+psycopg"
    assert parsed.password == "p@ss%word"
    assert parsed.query["sslmode"] == "require"
    assert settings.is_sqlite is False


@pytest.mark.parametrize(
    "raw_url",
    [
        "postgresql+psycopg://fake_user:p%40ss%25word@db.example.test:5432/redline?sslmode=require",
        "postgresql+asyncpg://fake_user:p%40ss%25word@db.example.test:5432/redline?sslmode=require",
        "sqlite:///tmp/redline-test.db",
        "sqlite:///:memory:",
    ],
)
def test_database_url_leaves_other_schemes_untouched(monkeypatch, raw_url: str):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", f"  {raw_url}  ")

    settings = Settings(_env_file=None)

    assert settings.database_url == raw_url


@pytest.mark.parametrize("blank_value", ["", "   ", "\t\n"])
def test_blank_redline_database_url_raises_and_does_not_fall_back(monkeypatch, blank_value: str):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("REDLINE_DATABASE_URL", blank_value)
    monkeypatch.setenv("DATABASE_URL", "postgres://fake_user:fake-secret-999@db.example.test:5432/redline")

    with pytest.raises(ValidationError, match="REDLINE_DATABASE_URL") as exc_info:
        Settings(_env_file=None)

    assert isinstance(exc_info.value, ValueError)
    assert "fake-secret-999" not in str(exc_info.value)


@pytest.mark.parametrize("blank_value", ["", "   ", "\t\n"])
def test_blank_database_url_raises_and_does_not_fall_back(monkeypatch, blank_value: str):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", blank_value)

    with pytest.raises(ValidationError, match="DATABASE_URL") as exc_info:
        Settings(_env_file=None)

    assert isinstance(exc_info.value, ValueError)
    assert "REDLINE_DATABASE_URL" not in str(exc_info.value)


def test_blank_database_url_in_dotenv_raises_and_names_variable(monkeypatch, tmp_path: Path):
    _clear_database_url_env(monkeypatch)
    env_file = tmp_path / ".env"

    env_file.write_text("DATABASE_URL=\n", encoding="utf-8")
    with pytest.raises(ValidationError, match="DATABASE_URL") as exc_info:
        Settings(_env_file=env_file)
    assert "REDLINE_DATABASE_URL" not in str(exc_info.value)

    env_file.write_text(
        'REDLINE_DATABASE_URL="   "\n'
        "DATABASE_URL=postgres://fake_user:fake-secret-888@db.example.test:5432/redline\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="REDLINE_DATABASE_URL") as exc_info:
        Settings(_env_file=env_file)
    assert "fake-secret-888" not in str(exc_info.value)


def test_blank_database_url_kwarg_raises(monkeypatch):
    _clear_database_url_env(monkeypatch)

    with pytest.raises(ValidationError, match="REDLINE_DATABASE_URL"):
        Settings(_env_file=None, database_url="   ")


def test_production_rejects_default_database_url_when_nothing_configured(monkeypatch):
    _clear_database_url_env(monkeypatch)

    with pytest.raises(ValidationError, match="DATABASE_URL or REDLINE_DATABASE_URL") as exc_info:
        Settings(
            _env_file=None,
            environment="production",
            auth_secret="prod-secret-32-bytes-minimum-value",
            cors_origins=("https://redline-production.vercel.app",),
            upload_storage_backend="persistent-local",
        )

    assert isinstance(exc_info.value, ValueError)
    assert DEFAULT_DATABASE_URL not in str(exc_info.value)
    assert "redline:redline" not in str(exc_info.value)


def test_production_accepts_heroku_database_url_only_and_normalizes_scheme(monkeypatch):
    _clear_database_url_env(monkeypatch)
    monkeypatch.setenv("DYNO", "web.1")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgres://fake_user:p%40ss%25word@ec2-1-2-3-4.example.test:5432/redline?sslmode=require",
    )

    settings = Settings(
        _env_file=None,
        environment="production",
        auth_secret="prod-secret-32-bytes-minimum-value",
        cors_origins=("https://redline-production.vercel.app",),
        upload_storage_backend="persistent-local",
    )

    assert settings.database_url == (
        "postgresql+psycopg://fake_user:p%40ss%25word@ec2-1-2-3-4.example.test:5432/redline?sslmode=require"
    )


def test_validation_error_messages_never_leak_database_password(monkeypatch):
    _clear_database_url_env(monkeypatch)
    secret_password = "FAKE_SECRET_42"
    url_with_secret = f"postgres://u:{secret_password}@h/d"

    with pytest.raises(ValidationError, match="REDLINE_AUTH_SECRET") as kwarg_exc:
        Settings(_env_file=None, database_url=url_with_secret, environment="production")
    assert secret_password not in str(kwarg_exc.value)

    monkeypatch.setenv("DATABASE_URL", url_with_secret)
    with pytest.raises(ValidationError, match="REDLINE_AUTH_SECRET") as env_exc:
        Settings(_env_file=None, environment="production")
    assert secret_password not in str(env_exc.value)
