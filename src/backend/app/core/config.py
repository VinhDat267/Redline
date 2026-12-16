import json
import math
import os
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url

from app.core.vector_config import EMBEDDING_DIMENSIONS


BACKEND_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ENV_FILE = BACKEND_ROOT / ".env"
DEFAULT_DATABASE_URL = "postgresql+psycopg://redline:redline@127.0.0.1:5432/redline"
DEFAULT_UPLOADS_DIR = str(BACKEND_ROOT / "uploads")
DEFAULT_AUTH_SECRET = "redline-week7-local-dev-secret"
LOCAL_CORS_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
LOCAL_CORS_ORIGIN_REGEX = r"https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$"
INSECURE_AUTH_SECRETS = {
    "",
    DEFAULT_AUTH_SECRET,
    "change-me",
    "replace-me",
    "replace-with-a-random-32-byte-secret",
}
LOCAL_ENVIRONMENTS = {"local", "dev", "development", "test"}
# Environment variables that hosting platforms set on every process. Seeing one of them
# means the app is deployed, so a local REDLINE_ENVIRONMENT is a configuration mistake
# that would otherwise run with the public development auth secret.
HOSTED_PLATFORM_ENV_VARS = ("DYNO", "RENDER", "FLY_APP_NAME", "RAILWAY_ENVIRONMENT_NAME", "K_SERVICE")
LOCAL_CORS_HOSTS = {"127.0.0.1", "localhost", "::1"}
UPLOAD_STORAGE_BACKENDS = {"local", "persistent-local", "ephemeral-demo", "object"}
EMAIL_PROVIDERS = {"disabled", "console", "smtp", "resend"}


class Settings(BaseSettings):
    app_name: str = "redline-backend"
    environment: str = "local"
    database_url: str = DEFAULT_DATABASE_URL
    uploads_dir: str = DEFAULT_UPLOADS_DIR
    upload_storage_backend: str = "local"
    object_storage_endpoint: str | None = None
    object_storage_bucket: str | None = None
    object_storage_region: str | None = None
    object_storage_access_key_id: str | None = None
    object_storage_secret_access_key: str | None = None
    object_storage_public_base_url: str | None = None
    document_upload_max_bytes: int = 25 * 1024 * 1024
    auth_secret: str = DEFAULT_AUTH_SECRET
    access_token_expire_minutes: int = 720
    invitation_ttl_days: int = 7
    google_client_id: str | None = None
    auth_cookie_secure: bool | None = None
    auth_cookie_samesite: str = "lax"
    auth_rate_limit_window_seconds: int = 300
    auth_register_rate_limit_max_attempts: int = 3
    auth_login_rate_limit_max_attempts: int = 5
    auth_password_change_rate_limit_max_attempts: int = 5
    auth_google_rate_limit_max_attempts: int = 10
    auth_avatar_upload_rate_limit_max_attempts: int = 20
    auth_email_verification_rate_limit_max_attempts: int = 5
    invitation_email_rate_limit_window_seconds: int = 86400
    invitation_email_rate_limit_per_actor: int = 50
    invitation_email_rate_limit_per_project: int = 50
    invitation_email_rate_limit_per_recipient: int = 3
    email_provider: str = "disabled"
    email_from_address: str = "noreply@redline.local"
    email_from_name: str = "Redline"
    frontend_base_url: str | None = None
    email_verification_ttl_hours: int = 24
    email_timeout_seconds: float = 10.0
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    resend_api_key: str | None = None
    resend_api_base_url: str = "https://api.resend.com"
    trusted_proxy_hops: int = 0
    demo_seed_enabled: bool | None = None
    cors_origins: Annotated[tuple[str, ...], NoDecode] = LOCAL_CORS_ORIGINS
    cors_origin_regex: str | None = LOCAL_CORS_ORIGIN_REGEX
    ai_primary_provider: str = "gemini"
    ai_gemini_api_key: str | None = None
    ai_gemini_model: str = "gemini-3.1-flash-lite"
    ai_fallback_provider: str = ""
    ai_openai_api_key: str | None = None
    ai_openai_model: str = "gpt-4.1-mini"
    ai_openai_base_url: str | None = None
    ai_openai_fallback_api_key: str | None = None
    ai_openai_fallback_model: str | None = None
    ai_openai_fallback_base_url: str | None = None
    ai_interactive_timeout_seconds: float = 30.0
    ai_interactive_max_retries: int = 1
    ai_batch_worker_enabled: bool = True
    ai_batch_concurrency: int = 2
    ai_batch_poll_interval_ms: int = 2000
    ai_batch_stale_item_seconds: int = 300
    ai_batch_stale_job_seconds: int = 600
    ai_batch_inter_item_delay: float = 0.5
    ai_review_batch_size: int = 25
    ai_review_batch_max_chars: int = 30000
    ai_review_max_items_per_job: int = 500
    ai_rate_limit_window_seconds: int = 60
    ai_chat_rate_limit_max_attempts: int = 10
    ai_summary_rate_limit_max_attempts: int = 5
    ai_review_draft_rate_limit_max_attempts: int = 10
    ai_batch_rate_limit_max_attempts: int = 3
    rag_embedding_provider: str = "local-hash"
    rag_embedding_base_url: str | None = None
    rag_embedding_api_key: str | None = None
    rag_embedding_model: str = "gemini-embedding-2"
    rag_embedding_dimensions: int = EMBEDDING_DIMENSIONS
    rag_embedding_timeout_seconds: float = 30.0
    rag_embedding_batch_size: int = 64
    rag_embedding_fallback_to_local_hash: bool = True
    contract_chat_streaming_enabled: bool = True
    contract_chat_llm_enabled: bool = True
    pdf_ocr_enabled: bool = True
    tesseract_cmd: str | None = None
    tessdata_prefix: str | None = None
    pdf_ocr_languages: str = "eng+vie"
    pdf_ocr_min_confidence: float = 65.0
    pdf_ocr_min_retained_tokens: int = 12
    pdf_ocr_max_low_confidence_token_ratio: float = 0.40
    pdf_ocr_dpi: int = 200
    pdf_text_min_chars_per_page: int = 40
    pdf_text_min_tokens_per_page: int = 8
    pdf_text_min_printable_ratio: float = 0.85
    pdf_text_max_duplicate_token_ratio: float = 0.85
    pdf_blank_page_max_ink_ratio: float = 0.005
    docx_max_entries: int = 500
    docx_max_uncompressed_bytes: int = 100_000_000
    pdf_max_pages: int = 200
    pdf_max_ocr_pages: int = 50
    pdf_max_pixmap_pixels: int = 25_000_000
    pdf_ocr_page_timeout_seconds: int = 30

    model_config = SettingsConfigDict(
        env_file=BACKEND_ENV_FILE,
        env_prefix="REDLINE_",
        extra="ignore",
        hide_input_in_errors=True,
    )

    @model_validator(mode="before")
    @classmethod
    def apply_database_url_fallback(cls, data: object) -> object:
        if not isinstance(data, dict) or "database_url" in data:
            return data
        fallback_value = os.environ.get("DATABASE_URL")
        if fallback_value is None:
            return data
        if not fallback_value.strip():
            raise ValueError("DATABASE_URL must not be blank")
        return {
            **data,
            "database_url": _normalize_database_url(fallback_value, source_name="DATABASE_URL"),
        }

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: object) -> str | object:
        if isinstance(value, str):
            return _normalize_database_url(value, source_name="REDLINE_DATABASE_URL")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> tuple[str, ...] | object:
        if isinstance(value, str):
            raw_value = value.strip()
            if not raw_value:
                return tuple()
            if raw_value.startswith("["):
                parsed_value = json.loads(raw_value)
                if not isinstance(parsed_value, list):
                    raise ValueError("REDLINE_CORS_ORIGINS must be a JSON array or comma-separated origins")
                return tuple(str(origin).strip() for origin in parsed_value if str(origin).strip())
            return tuple(origin.strip() for origin in raw_value.split(",") if origin.strip())
        return value

    @field_validator("cors_origin_regex", mode="before")
    @classmethod
    def parse_cors_origin_regex(cls, value: object) -> str | None | object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def validate_runtime_settings(self) -> "Settings":
        uploads_path = Path(self.uploads_dir)
        if not uploads_path.is_absolute():
            self.uploads_dir = str(BACKEND_ROOT / uploads_path)

        normalized_environment = self.environment.strip().lower()
        if not normalized_environment:
            raise ValueError("REDLINE_ENVIRONMENT must not be blank")
        if normalized_environment in LOCAL_ENVIRONMENTS:
            platform_marker = _detect_hosted_platform_marker()
            if platform_marker:
                raise ValueError(
                    f"REDLINE_ENVIRONMENT={normalized_environment} is only for local development, but "
                    f"{platform_marker} is set, so this process is running on a hosting platform. "
                    "Set REDLINE_ENVIRONMENT=production (or staging)."
                )
        auth_secret = self.auth_secret.strip()
        auth_cookie_samesite = self.auth_cookie_samesite.strip().lower()
        upload_storage_backend = self.upload_storage_backend.strip().lower()
        self.environment = normalized_environment
        self.auth_secret = auth_secret
        self.auth_cookie_samesite = auth_cookie_samesite
        self.upload_storage_backend = upload_storage_backend
        self.google_client_id = _normalize_optional_identifier(self.google_client_id)
        self.cors_origins = tuple(_normalize_cors_origin(origin) for origin in self.cors_origins)

        if upload_storage_backend not in UPLOAD_STORAGE_BACKENDS:
            raise ValueError(
                "REDLINE_UPLOAD_STORAGE_BACKEND must be one of: local, persistent-local, ephemeral-demo, object"
            )
        if self.document_upload_max_bytes <= 0:
            raise ValueError("REDLINE_DOCUMENT_UPLOAD_MAX_BYTES must be greater than 0")
        for bound_name, bound_value in (
            ("REDLINE_DOCX_MAX_ENTRIES", self.docx_max_entries),
            ("REDLINE_DOCX_MAX_UNCOMPRESSED_BYTES", self.docx_max_uncompressed_bytes),
            ("REDLINE_PDF_MAX_PAGES", self.pdf_max_pages),
            ("REDLINE_PDF_MAX_OCR_PAGES", self.pdf_max_ocr_pages),
            ("REDLINE_PDF_MAX_PIXMAP_PIXELS", self.pdf_max_pixmap_pixels),
            ("REDLINE_PDF_OCR_PAGE_TIMEOUT_SECONDS", self.pdf_ocr_page_timeout_seconds),
        ):
            if bound_value <= 0:
                raise ValueError(f"{bound_name} must be greater than 0")
        if self.trusted_proxy_hops < 0:
            raise ValueError("REDLINE_TRUSTED_PROXY_HOPS must be 0 or greater")
        if self.invitation_ttl_days <= 0:
            raise ValueError("REDLINE_INVITATION_TTL_DAYS must be greater than 0")
        if not math.isfinite(self.ai_interactive_timeout_seconds) or self.ai_interactive_timeout_seconds <= 0:
            raise ValueError("REDLINE_AI_INTERACTIVE_TIMEOUT_SECONDS must be greater than 0")
        if self.ai_interactive_max_retries < 1:
            raise ValueError("REDLINE_AI_INTERACTIVE_MAX_RETRIES must be 1 or greater")
        if self.rag_embedding_dimensions != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"REDLINE_RAG_EMBEDDING_DIMENSIONS must match pgvector schema dimension {EMBEDDING_DIMENSIONS}"
            )
        if upload_storage_backend == "object":
            self.object_storage_endpoint = _normalize_optional_string(self.object_storage_endpoint)
            self.object_storage_bucket = _normalize_optional_string(self.object_storage_bucket)
            self.object_storage_region = _normalize_optional_string(self.object_storage_region)
            self.object_storage_access_key_id = _normalize_optional_string(self.object_storage_access_key_id)
            self.object_storage_secret_access_key = _normalize_optional_string(self.object_storage_secret_access_key)
            self.object_storage_public_base_url = _normalize_optional_url(self.object_storage_public_base_url)
            if not self.object_storage_bucket:
                raise ValueError("REDLINE_OBJECT_STORAGE_BUCKET is required when upload storage backend is object")
            if not self.object_storage_access_key_id or not self.object_storage_secret_access_key:
                raise ValueError(
                    "REDLINE_OBJECT_STORAGE_ACCESS_KEY_ID and "
                    "REDLINE_OBJECT_STORAGE_SECRET_ACCESS_KEY are required when upload storage backend is object"
                )

        if normalized_environment not in LOCAL_ENVIRONMENTS:
            if auth_secret in INSECURE_AUTH_SECRETS or len(auth_secret) < 32:
                raise ValueError(
                    "REDLINE_AUTH_SECRET must be set to a unique secret with at least "
                    "32 characters outside local development"
                )

            cors_regex = self.cors_origin_regex
            if cors_regex == LOCAL_CORS_ORIGIN_REGEX:
                cors_regex = None
            elif cors_regex:
                raise ValueError(
                    "REDLINE_CORS_ORIGIN_REGEX is not allowed outside local development; "
                    "use exact REDLINE_CORS_ORIGINS values"
                )
            self.cors_origin_regex = cors_regex

            if not self.cors_origins:
                raise ValueError("REDLINE_CORS_ORIGINS must list the deployed frontend origin")
            for origin in self.cors_origins:
                parsed_origin = urlparse(origin)
                if parsed_origin.scheme != "https" or parsed_origin.hostname in LOCAL_CORS_HOSTS:
                    raise ValueError(
                        "REDLINE_CORS_ORIGINS must contain exact HTTPS deployed frontend origins"
                    )

            if upload_storage_backend == "local":
                raise ValueError(
                    "REDLINE_UPLOAD_STORAGE_BACKEND=local is only for local development. "
                    "Use persistent-local with a durable mounted uploads directory, or "
                    "ephemeral-demo for demo-only Heroku deployments where uploaded files "
                    "may be lost on dyno restart."
                )

            if self.database_url == DEFAULT_DATABASE_URL:
                raise ValueError(
                    "DATABASE_URL or REDLINE_DATABASE_URL must be set outside local development"
                )

        if auth_cookie_samesite not in {"lax", "strict", "none"}:
            raise ValueError("REDLINE_AUTH_COOKIE_SAMESITE must be one of: lax, strict, none")
        if auth_cookie_samesite == "none" and not self.auth_cookie_secure_enabled:
            raise ValueError("REDLINE_AUTH_COOKIE_SECURE must be true when SameSite=None")

        email_provider = self.email_provider.strip().lower()
        if email_provider not in EMAIL_PROVIDERS:
            raise ValueError("REDLINE_EMAIL_PROVIDER must be one of: disabled, console, smtp, resend")
        self.email_provider = email_provider
        self.email_from_address = self.email_from_address.strip() or "noreply@redline.local"
        self.email_from_name = self.email_from_name.strip() or "Redline"
        self.frontend_base_url = _normalize_optional_url(self.frontend_base_url)
        self.smtp_host = _normalize_optional_string(self.smtp_host)
        self.smtp_username = _normalize_optional_string(self.smtp_username)
        self.smtp_password = _normalize_optional_string(self.smtp_password)
        self.resend_api_key = _normalize_optional_string(self.resend_api_key)
        self.resend_api_base_url = _normalize_optional_url(self.resend_api_base_url) or "https://api.resend.com"

        if self.invitation_email_rate_limit_window_seconds <= 0:
            raise ValueError(
                "REDLINE_INVITATION_EMAIL_RATE_LIMIT_WINDOW_SECONDS must be greater than 0"
            )
        if self.email_verification_ttl_hours <= 0:
            raise ValueError("REDLINE_EMAIL_VERIFICATION_TTL_HOURS must be greater than 0")
        if not math.isfinite(self.email_timeout_seconds) or self.email_timeout_seconds <= 0:
            raise ValueError("REDLINE_EMAIL_TIMEOUT_SECONDS must be greater than 0")
        if email_provider == "smtp":
            if not self.smtp_host:
                raise ValueError("REDLINE_SMTP_HOST is required when REDLINE_EMAIL_PROVIDER=smtp")
            if self.smtp_port <= 0:
                raise ValueError("REDLINE_SMTP_PORT must be greater than 0")
            if self.smtp_use_tls and self.smtp_use_ssl:
                raise ValueError("REDLINE_SMTP_USE_TLS and REDLINE_SMTP_USE_SSL cannot both be true")
        if email_provider == "resend" and not self.resend_api_key:
            raise ValueError("REDLINE_RESEND_API_KEY is required when REDLINE_EMAIL_PROVIDER=resend")

        if normalized_environment not in LOCAL_ENVIRONMENTS:
            if email_provider == "console":
                raise ValueError("REDLINE_EMAIL_PROVIDER=console is only allowed in local development")
            if email_provider in {"smtp", "resend"}:
                if "@" not in self.email_from_address or self.email_from_address.lower().endswith(".local"):
                    raise ValueError(
                        "REDLINE_EMAIL_FROM_ADDRESS must be a routable non-.local email address "
                        "outside local development"
                    )
            if self.frontend_base_url is not None:
                parsed_frontend = urlparse(self.frontend_base_url)
                if (
                    parsed_frontend.scheme != "https"
                    or not parsed_frontend.netloc
                    or parsed_frontend.hostname in LOCAL_CORS_HOSTS
                ):
                    raise ValueError(
                        "REDLINE_FRONTEND_BASE_URL must be an HTTPS non-localhost URL outside local development"
                    )

        return self

    @property
    def is_sqlite(self) -> bool:
        return make_url(self.database_url).drivername.startswith("sqlite")

    @property
    def auth_cookie_secure_enabled(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return self.environment not in LOCAL_ENVIRONMENTS

    @property
    def demo_seed_is_enabled(self) -> bool:
        if self.demo_seed_enabled is not None:
            return self.demo_seed_enabled
        return self.environment in LOCAL_ENVIRONMENTS


def _normalize_database_url(value: str, *, source_name: str = "REDLINE_DATABASE_URL") -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{source_name} must not be blank")
    scheme, separator, remainder = normalized.partition("://")
    if separator and scheme.lower() in {"postgres", "postgresql"}:
        return f"postgresql+psycopg://{remainder}"
    return normalized


def _normalize_cors_origin(origin: str) -> str:
    normalized_origin = origin.strip().rstrip("/")
    parsed_origin = urlparse(normalized_origin)
    if (
        not normalized_origin
        or "*" in normalized_origin
        or parsed_origin.scheme not in {"http", "https"}
        or not parsed_origin.netloc
        or parsed_origin.path
        or parsed_origin.params
        or parsed_origin.query
        or parsed_origin.fragment
    ):
        raise ValueError("REDLINE_CORS_ORIGINS must contain exact origins without paths or wildcards")
    return normalized_origin


def _detect_hosted_platform_marker() -> str | None:
    for name in HOSTED_PLATFORM_ENV_VARS:
        if os.environ.get(name, "").strip():
            return name
    return None


def _normalize_optional_string(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def _normalize_optional_identifier(value: str | None) -> str | None:
    normalized = _normalize_optional_string(value)
    if normalized is None:
        return None
    if len(normalized) >= 2 and (
        (normalized[0] == '"' and normalized[-1] == '"')
        or (normalized[0] == "'" and normalized[-1] == "'")
    ):
        normalized = normalized[1:-1].strip()
    return normalized or None


def _normalize_optional_url(value: str | None) -> str | None:
    normalized = _normalize_optional_string(value)
    if normalized is None:
        return None
    return normalized.rstrip("/")


settings = Settings()
