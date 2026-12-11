from pathlib import Path
from io import StringIO

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import BACKEND_ROOT, settings


def test_alembic_head_applies_expanded_parser_truth_schema(tmp_path: Path):
    database_file = tmp_path / "alembic-parser.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        settings.database_url = database_url
        command.upgrade(alembic_config, "head")

        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
        )
        inspector = inspect(engine)
        table_names = set(inspector.get_table_names())
        document_version_columns = {
            column["name"] for column in inspector.get_columns("document_versions")
        }
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        document_block_columns = {
            column["name"] for column in inspector.get_columns("document_blocks")
        }
        document_block_unique_constraints = {
            constraint["name"]: set(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("document_blocks")
        }
        compare_run_columns = {column["name"] for column in inspector.get_columns("compare_runs")}
        change_item_columns = {column["name"] for column in inspector.get_columns("change_items")}
        ai_review_draft_columns = {
            column["name"] for column in inspector.get_columns("ai_review_drafts")
        }
        ai_batch_job_columns = {column["name"] for column in inspector.get_columns("ai_batch_jobs")}
        ai_batch_job_item_columns = {
            column["name"] for column in inspector.get_columns("ai_batch_job_items")
        }

        assert {
            "document_parse_runs",
            "document_surfaces",
            "document_tables",
            "document_table_columns",
            "document_table_rows",
            "document_table_cells",
            "ai_batch_jobs",
            "ai_batch_job_items",
            "auth_rate_limit_buckets",
        } <= table_names
        assert {"password_hash", "google_sub", "token_version"} <= user_columns
        assert "active_parse_run_id" in document_version_columns
        assert {
            "parse_run_id",
            "surface_id",
            "surface_order_index",
            "embedding_vector",
        } <= document_block_columns
        assert document_block_unique_constraints["uq_document_block_parse_run_key"] == {
            "parse_run_id",
            "block_key",
        }
        assert {
            "source_parse_run_id",
            "target_parse_run_id",
            "compare_version",
            "warning_count",
            "summary_json",
        } <= compare_run_columns
        assert {
            "surface_type",
            "surface_key",
            "container_type",
            "container_key",
            "table_key",
            "row_key",
            "change_context_json",
            "structured_diff_json",
        } <= change_item_columns
        assert {
            "provider_used",
            "fallback_used",
            "error_message",
        } <= ai_review_draft_columns
        assert {
            "compare_run_id",
            "job_type",
            "status",
            "requested_count",
            "processed_count",
            "generated_count",
            "failed_count",
            "force_regenerate",
            "use_rag",
            "requested_by_user_id",
            "error_message",
            "started_at",
            "completed_at",
            "last_heartbeat_at",
            "created_at",
            "updated_at",
        } <= ai_batch_job_columns
        assert {
            "job_id",
            "change_item_id",
            "status",
            "provider_used",
            "fallback_used",
            "error_message",
            "attempt_count",
            "started_at",
            "completed_at",
            "last_heartbeat_at",
            "created_at",
            "updated_at",
        } <= ai_batch_job_item_columns
    finally:
        settings.database_url = original_database_url


def test_alembic_offline_sql_generation_covers_parser_truth_migrations():
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    output = StringIO()
    alembic_config.output_buffer = output
    original_database_url = settings.database_url

    try:
        settings.database_url = "postgresql+psycopg://redline:redline@127.0.0.1:5432/redline"
        command.upgrade(alembic_config, "head", sql=True)
    finally:
        settings.database_url = original_database_url

    generated_sql = output.getvalue()
    assert "CREATE TABLE document_parse_runs" in generated_sql
    assert "legacy-v1-body-only" in generated_sql
    assert "CREATE TABLE auth_rate_limit_buckets" in generated_sql
    assert (
        "CREATE UNIQUE INDEX ix_ai_batch_jobs_compare_run_active "
        "ON ai_batch_jobs (compare_run_id) WHERE status IN ('queued','running')"
    ) in generated_sql


def test_alembic_env_escapes_percent_in_database_url(tmp_path: Path):
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    output = StringIO()
    alembic_config.output_buffer = output
    original_url = settings.database_url
    try:
        settings.database_url = "postgresql+psycopg://redline:p%40ss%25word@127.0.0.1:5432/redline"
        command.upgrade(alembic_config, "head", sql=True)
    finally:
        settings.database_url = original_url
    sql_text = output.getvalue()
    assert "halfvec(3072)" in sql_text
    assert "halfvec_cosine_ops" in sql_text
    assert "UPDATE users SET email_verified = true WHERE google_sub IS NOT NULL" in sql_text
    assert "invite_token_hash" in sql_text
    assert "expires_at_epoch" in sql_text


def test_phase1_migration_upgrade_and_downgrade_sqlite_and_offline_postgres(tmp_path: Path):
    database_file = tmp_path / "alembic-phase1.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        settings.database_url = database_url
        command.upgrade(alembic_config, "j4k5l6m7n8o9")

        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
        )
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (email, display_name, password_hash, google_sub, token_version, is_active, created_at, updated_at) "
                    "VALUES "
                    "('oauth@example.com', 'OAuth User', NULL, 'google-sub-1', 0, 1, '2026-01-01', '2026-01-01'), "
                    "('local@example.com', 'Local User', 'hash', NULL, 0, 1, '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO user_notifications (user_id, notification_type, title) "
                    "VALUES (1, 'info', 'Test SQLite defaults')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO auth_rate_limit_buckets (bucket_key, window_start_epoch, attempt_count, updated_at_epoch) "
                    "VALUES ('login:1.2.3.4', 1000, 2, 1005)"
                )
            )

        command.upgrade(alembic_config, "head")

        inspector = inspect(engine)
        assert "email_verified" in {c["name"] for c in inspector.get_columns("users")}
        assert "invite_token_hash" in {c["name"] for c in inspector.get_columns("project_invitations")}
        assert "ix_project_invitations_invite_token_hash" in {
            idx["name"] for idx in inspector.get_indexes("project_invitations")
        }
        assert "expires_at_epoch" in {
            c["name"] for c in inspector.get_columns("auth_rate_limit_buckets")
        }
        assert "ix_auth_rate_limit_buckets_expires_at_epoch" in {
            idx["name"] for idx in inspector.get_indexes("auth_rate_limit_buckets")
        }

        with engine.connect() as conn:
            rows = conn.execute(text("SELECT email, email_verified FROM users ORDER BY email")).fetchall()
            assert rows == [("local@example.com", 0), ("oauth@example.com", 1)]
            expires_at = conn.execute(
                text("SELECT expires_at_epoch FROM auth_rate_limit_buckets WHERE bucket_key = 'login:1.2.3.4'")
            ).scalar_one()
            assert expires_at == 1300
            is_read = conn.execute(text("SELECT is_read FROM user_notifications")).scalar_one()
            assert is_read == 0

        command.downgrade(alembic_config, "j4k5l6m7n8o9")
        inspector = inspect(engine)
        assert "email_verified" not in {c["name"] for c in inspector.get_columns("users")}
        assert "invite_token_hash" not in {
            c["name"] for c in inspector.get_columns("project_invitations")
        }
        assert "expires_at_epoch" not in {
            c["name"] for c in inspector.get_columns("auth_rate_limit_buckets")
        }

        command.upgrade(alembic_config, "head")
        engine.dispose()

        pg_down_k5 = StringIO()
        pg_cfg_k5 = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_cfg_k5.output_buffer = pg_down_k5
        settings.database_url = "postgresql+psycopg://redline:p%40ss%25word@127.0.0.1:5432/redline"
        command.downgrade(pg_cfg_k5, "k5l6m7n8o9p0:j4k5l6m7n8o9", sql=True)
        k5_down_sql = pg_down_k5.getvalue()
        assert "DROP INDEX IF EXISTS ix_document_blocks_embedding_vector_hnsw" in k5_down_sql
        assert "vector(3072)" in k5_down_sql

        pg_down_e5 = StringIO()
        pg_cfg_e5 = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_cfg_e5.output_buffer = pg_down_e5
        command.downgrade(pg_cfg_e5, "e5b7c1a9d2f4:c76f8a2d1b44", sql=True)
        e5_down_sql = pg_down_e5.getvalue()
        assert "!oauth-only-locked!" in e5_down_sql
        assert "pbkdf2_sha256" not in e5_down_sql
    finally:
        settings.database_url = original_database_url
