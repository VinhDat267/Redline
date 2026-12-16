from pathlib import Path
from io import StringIO

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text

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


def test_phase2_fk_ondelete_migration_sqlite_and_offline_postgres(tmp_path: Path):
    database_file = tmp_path / "alembic-phase2-fk.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        # 1. Offline PostgreSQL SQL verification (upgrade + downgrade) without live DB connection.
        pg_up_buf = StringIO()
        pg_up_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_up_cfg.output_buffer = pg_up_buf
        settings.database_url = "postgresql+psycopg://redline:p%40ss%25word@127.0.0.1:5432/redline"
        command.upgrade(pg_up_cfg, "k5l6m7n8o9p0:head", sql=True)
        pg_up_sql = pg_up_buf.getvalue()

        assert "ON DELETE CASCADE" in pg_up_sql
        assert "ON DELETE SET NULL" in pg_up_sql
        assert "DROP CONSTRAINT IF EXISTS" in pg_up_sql
        assert "fk_document_versions_active_parse_run_id" in pg_up_sql
        assert "fk_chat_sessions_compare_run_id_compare_runs" in pg_up_sql
        assert "chat_attempts_user_message_id_fkey" in pg_up_sql
        assert "chat_attempts_supersedes_attempt_id_fkey" in pg_up_sql
        assert "document_table_rows_document_block_id_fkey" in pg_up_sql
        assert "document_table_cells_column_id_fkey" in pg_up_sql
        assert "change_items_source_version_id_fkey" in pg_up_sql
        assert "project_invitations_project_id_fkey" in pg_up_sql
        assert "activity_logs_user_id_fkey" not in pg_up_sql
        assert "chat_sessions_created_by_user_id_fkey" not in pg_up_sql
        assert "review_comments_author_user_id_fkey" not in pg_up_sql

        pg_down_buf = StringIO()
        pg_down_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_down_cfg.output_buffer = pg_down_buf
        command.downgrade(pg_down_cfg, "l6m7n8o9p0q1:k5l6m7n8o9p0", sql=True)
        pg_down_sql = pg_down_buf.getvalue()
        assert "DROP CONSTRAINT IF EXISTS" in pg_down_sql
        assert "ON DELETE CASCADE" not in pg_down_sql
        assert "ON DELETE SET NULL" not in pg_down_sql

        # 2. Live SQLite upgrade -> PRAGMA foreign_keys=ON enforcement -> downgrade -> upgrade.
        settings.database_url = database_url
        command.upgrade(alembic_config, "head")

        engine = create_engine(database_url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _set_sqlite_fk_pragma(dbapi_connection, _connection_record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

        inspector = inspect(engine)
        fk_map = {
            (table, tuple(fk["constrained_columns"])): fk["options"].get("ondelete")
            for table in inspector.get_table_names()
            for fk in inspector.get_foreign_keys(table)
        }
        assert fk_map[("project_invitations", ("project_id",))] == "CASCADE"
        assert fk_map[("user_notifications", ("user_id",))] == "CASCADE"
        assert fk_map[("document_versions", ("active_parse_run_id",))] == "SET NULL"
        assert fk_map[("document_table_rows", ("document_block_id",))] == "CASCADE"
        assert fk_map[("document_table_cells", ("column_id",))] == "SET NULL"
        assert fk_map[("change_items", ("source_version_id",))] == "CASCADE"
        assert fk_map[("change_items", ("target_version_id",))] == "CASCADE"
        assert fk_map[("change_items", ("source_block_id",))] == "SET NULL"
        assert fk_map[("change_items", ("target_block_id",))] == "SET NULL"
        assert fk_map[("chat_sessions", ("compare_run_id",))] == "CASCADE"
        assert fk_map[("chat_attempts", ("user_message_id",))] == "CASCADE"
        assert fk_map[("chat_attempts", ("supersedes_attempt_id",))] == "SET NULL"
        assert fk_map[("activity_logs", ("user_id",))] is None
        assert fk_map[("chat_sessions", ("created_by_user_id",))] is None
        assert fk_map[("review_comments", ("author_user_id",))] is None

        with engine.begin() as conn:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
            conn.execute(
                text(
                    "INSERT INTO users (id, email, display_name, password_hash, token_version, is_active, email_verified, created_at, updated_at) "
                    "VALUES (1, 'mig@example.com', 'Mig', 'hash', 0, 1, 1, '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO projects (id, name, created_at, updated_at) "
                    "VALUES (1, 'Mig Project', '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO documents (id, project_id, title, created_at, updated_at) "
                    "VALUES (1, 1, 'Mig Doc', '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO document_versions (id, document_id, version_label, file_name, file_path, uploaded_by_user_id, parse_status, uploaded_at) "
                    "VALUES (1, 1, 'v1', 'v1.docx', 'v1.docx', 1, 'parsed', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO document_parse_runs (id, document_version_id, parser_version, status, started_at, warning_count) "
                    "VALUES (1, 1, 'v2', 'parsed', '2026-01-01', 0)"
                )
            )
            conn.execute(text("UPDATE document_versions SET active_parse_run_id = 1 WHERE id = 1"))
            conn.execute(
                text(
                    "INSERT INTO document_surfaces (id, parse_run_id, surface_type, surface_key, logical_order_index) "
                    "VALUES (1, 1, 'body', 'body-main', 0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO document_blocks (id, document_version_id, parse_run_id, surface_id, block_key, block_type, order_index, surface_order_index, raw_content, normalized_content) "
                    "VALUES (1, 1, 1, 1, 'b1', 'table_row', 0, 0, 'x', 'x')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO document_tables (id, document_version_id, parse_run_id, surface_id, table_key, table_order_index, header_strategy) "
                    "VALUES (1, 1, 1, 1, 't1', 0, 'first_row')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO document_table_columns (id, table_id, column_key, column_index, header_text, normalized_header_text, source_kind) "
                    "VALUES (1, 1, 'c1', 0, 'H', 'h', 'cell')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO document_table_rows (id, table_id, document_block_id, row_key, row_index, is_header_row, structured_row_json) "
                    "VALUES (1, 1, 1, 'r1', 0, 0, '{}')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO document_table_cells (id, row_id, column_id, cell_key, column_index, raw_content, normalized_content, row_span, col_span) "
                    "VALUES (1, 1, 1, 'cell1', 0, 'A', 'a', 1, 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO compare_runs (id, source_version_id, target_version_id, source_parse_run_id, target_parse_run_id, triggered_by_user_id, compare_version, compare_status, started_at, warning_count) "
                    "VALUES (1, 1, 1, 1, 1, 1, 'v1', 'completed', '2026-01-01', 0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO change_items (id, compare_run_id, source_version_id, target_version_id, source_block_id, target_block_id, change_type, surface_type, surface_key, review_status, assignee_user_id, created_at, updated_at) "
                    "VALUES (1, 1, 1, 1, 1, 1, 'modified', 'body', 'body-main', 'open', 1, '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO chat_sessions (id, contract_id, draft_id, compare_run_id, created_by_user_id, title, created_at, updated_at) "
                    "VALUES (1, 1, 1, 1, 1, 'c', '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO chat_messages (id, session_id, role, content, created_at, updated_at) "
                    "VALUES (1, 1, 'user', 'hi', '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO chat_attempts (id, session_id, draft_id, user_message_id, supersedes_attempt_id, status, client_request_id, created_at, updated_at) "
                    "VALUES (1, 1, 1, 1, NULL, 'failed', 'r1', '2026-01-01', '2026-01-01'), "
                    "(2, 1, 1, 1, 1, 'completed', 'r2', '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(text("DELETE FROM documents WHERE id = 1"))
            assert conn.execute(text("SELECT COUNT(*) FROM chat_attempts")).scalar_one() == 0
            assert conn.execute(text("SELECT COUNT(*) FROM document_table_cells")).scalar_one() == 0

        engine.dispose()

        command.downgrade(alembic_config, "k5l6m7n8o9p0")
        engine_down = create_engine(database_url, connect_args={"check_same_thread": False})
        down_fk_map = {
            (table, tuple(fk["constrained_columns"])): fk["options"].get("ondelete")
            for table in inspect(engine_down).get_table_names()
            for fk in inspect(engine_down).get_foreign_keys(table)
        }
        assert down_fk_map[("chat_attempts", ("user_message_id",))] is None
        assert down_fk_map[("project_invitations", ("project_id",))] is None
        engine_down.dispose()

        command.upgrade(alembic_config, "head")
        engine_up = create_engine(database_url, connect_args={"check_same_thread": False})
        up_fk_map = {
            (table, tuple(fk["constrained_columns"])): fk["options"].get("ondelete")
            for table in inspect(engine_up).get_table_names()
            for fk in inspect(engine_up).get_foreign_keys(table)
        }
        assert up_fk_map[("chat_attempts", ("user_message_id",))] == "CASCADE"
        assert up_fk_map[("project_invitations", ("project_id",))] == "CASCADE"
        engine_up.dispose()
    finally:
        settings.database_url = original_database_url


def test_project_role_migration_maps_legacy_roles_and_constrains_values(tmp_path: Path):
    database_file = tmp_path / "alembic-roles.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        settings.database_url = database_url
        command.upgrade(alembic_config, "l6m7n8o9p0q1")

        engine = create_engine(database_url, connect_args={"check_same_thread": False})
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, display_name, password_hash, token_version, is_active, "
                    "email_verified, created_at, updated_at) VALUES "
                    "(1, 'a@example.com', 'A', 'hash', 0, 1, 1, '2026-01-01', '2026-01-01'), "
                    "(2, 'b@example.com', 'B', 'hash', 0, 1, 1, '2026-01-01', '2026-01-01'), "
                    "(3, 'c@example.com', 'C', 'hash', 0, 1, 1, '2026-01-01', '2026-01-01'), "
                    "(4, 'd@example.com', 'D', 'hash', 0, 1, 1, '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO projects (id, name, created_at, updated_at) "
                    "VALUES (1, 'Legacy roles', '2026-01-01', '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO project_members (project_id, user_id, role, joined_at) VALUES "
                    "(1, 1, 'owner', '2026-01-01'), (1, 2, ' Admin ', '2026-01-01'), "
                    "(1, 3, 'member', '2026-01-01'), (1, 4, NULL, '2026-01-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO project_invitations (project_id, email, role, status, created_at, updated_at) VALUES "
                    "(1, 'legacy@example.com', 'member', 'accepted', '2026-01-01', '2026-01-01'), "
                    "(1, 'viewer@example.com', 'VIEWER', 'pending', '2026-01-01', '2026-01-01')"
                )
            )

        command.upgrade(alembic_config, "m7n8o9p0q1r2")

        with engine.connect() as conn:
            member_roles = conn.execute(
                text("SELECT user_id, role FROM project_members ORDER BY user_id")
            ).fetchall()
            assert member_roles == [(1, "owner"), (2, "admin"), (3, "editor"), (4, "editor")]
            invitation_roles = conn.execute(
                text("SELECT email, role FROM project_invitations ORDER BY email")
            ).fetchall()
            assert invitation_roles == [("legacy@example.com", "editor"), ("viewer@example.com", "viewer")]

        inspector = inspect(engine)
        for table in ("project_members", "project_invitations"):
            role_column = next(c for c in inspector.get_columns(table) if c["name"] == "role")
            assert role_column["nullable"] is False
            assert f"ck_{table}_role" in {ck["name"] for ck in inspector.get_check_constraints(table)}

        with engine.connect() as conn:
            conn.execute(text("PRAGMA foreign_keys=ON"))
            try:
                conn.execute(
                    text(
                        "INSERT INTO project_invitations (project_id, email, role, status, created_at, updated_at) "
                        "VALUES (1, 'bad@example.com', 'member', 'pending', '2026-01-01', '2026-01-01')"
                    )
                )
            except Exception as error:  # sqlite3.IntegrityError wrapped by SQLAlchemy
                assert "CHECK constraint failed" in str(error)
            else:
                raise AssertionError("role CHECK constraint did not reject an unknown role")

        command.downgrade(alembic_config, "l6m7n8o9p0q1")
        inspector = inspect(engine)
        for table in ("project_members", "project_invitations"):
            role_column = next(c for c in inspector.get_columns(table) if c["name"] == "role")
            assert role_column["nullable"] is True
            assert f"ck_{table}_role" not in {ck["name"] for ck in inspector.get_check_constraints(table)}

        command.upgrade(alembic_config, "head")
        engine.dispose()

        pg_sql = StringIO()
        pg_config = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_config.output_buffer = pg_sql
        settings.database_url = "postgresql+psycopg://redline:secret@127.0.0.1:5432/redline"
        command.upgrade(pg_config, "l6m7n8o9p0q1:m7n8o9p0q1r2", sql=True)
        upgrade_sql = pg_sql.getvalue()
        assert "UPDATE project_members SET role = 'editor'" in upgrade_sql
        assert "ALTER TABLE project_members ALTER COLUMN role SET NOT NULL" in upgrade_sql
        assert "CONSTRAINT ck_project_invitations_role CHECK" in upgrade_sql
    finally:
        settings.database_url = original_database_url


def test_project_invitation_expires_at_migration_backfills_and_enforces_not_null(tmp_path: Path):
    from datetime import UTC, datetime, timedelta

    database_file = tmp_path / "alembic-inv-expiry.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        settings.database_url = database_url
        command.upgrade(alembic_config, "m7n8o9p0q1r2")

        engine = create_engine(database_url, connect_args={"check_same_thread": False})
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO projects (id, name, created_at, updated_at) "
                    "VALUES (1, 'Expiry Migration', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO project_invitations (project_id, email, role, status, created_at, updated_at) VALUES "
                    "(1, 'pending@example.com', 'viewer', 'pending', '2026-01-01 00:00:00', '2026-01-01 00:00:00'), "
                    "(1, 'accepted@example.com', 'editor', 'accepted', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                )
            )

        before_upgrade = datetime.now(UTC)
        command.upgrade(alembic_config, "head")
        after_upgrade = datetime.now(UTC)

        inspector = inspect(engine)
        expires_col = next(c for c in inspector.get_columns("project_invitations") if c["name"] == "expires_at")
        assert expires_col["nullable"] is False

        with engine.connect() as conn:
            rows = dict(
                conn.execute(
                    text("SELECT email, expires_at FROM project_invitations")
                ).fetchall()
            )
            pending_exp = datetime.fromisoformat(rows["pending@example.com"]).replace(tzinfo=UTC)
            accepted_exp = datetime.fromisoformat(rows["accepted@example.com"]).replace(tzinfo=UTC)
            assert before_upgrade + timedelta(days=7) - timedelta(minutes=1) <= pending_exp <= after_upgrade + timedelta(days=7) + timedelta(minutes=1)
            assert accepted_exp == datetime(2026, 1, 8, 0, 0, 0, tzinfo=UTC)

            try:
                conn.execute(
                    text(
                        "INSERT INTO project_invitations (project_id, email, role, status, created_at, updated_at, expires_at) "
                        "VALUES (1, 'null-exp@example.com', 'viewer', 'pending', '2026-01-01', '2026-01-01', NULL)"
                    )
                )
            except Exception as error:
                assert "NOT NULL constraint failed" in str(error)
            else:
                raise AssertionError("expires_at NOT NULL constraint did not reject NULL")

        command.downgrade(alembic_config, "m7n8o9p0q1r2")
        inspector = inspect(engine)
        assert "expires_at" not in {c["name"] for c in inspector.get_columns("project_invitations")}

        command.upgrade(alembic_config, "head")
        engine.dispose()

        pg_sql = StringIO()
        pg_config = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_config.output_buffer = pg_sql
        settings.database_url = "postgresql+psycopg://redline:secret@127.0.0.1:5432/redline"
        command.upgrade(pg_config, "m7n8o9p0q1r2:head", sql=True)
        upgrade_sql = pg_sql.getvalue()
        assert "ADD COLUMN expires_at TIMESTAMP WITH TIME ZONE" in upgrade_sql
        assert "INTERVAL '7 days'" in upgrade_sql
        assert "ALTER TABLE project_invitations ALTER COLUMN expires_at SET NOT NULL" in upgrade_sql
    finally:
        settings.database_url = original_database_url


def test_composite_indexes_and_tz_aware_datetimes_migration_sqlite_and_offline_postgres(tmp_path: Path):
    database_file = tmp_path / "alembic-composite-tz.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        settings.database_url = database_url
        command.upgrade(alembic_config, "n8o9p0q1r2s3")

        engine = create_engine(database_url, connect_args={"check_same_thread": False})
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO projects (id, name, created_at, updated_at) "
                    "VALUES (1, 'Composite Index Project', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                )
            )

        command.upgrade(alembic_config, "o9p0q1r2s3t4")

        inspector = inspect(engine)
        assert "ix_documents_project_id_document_type" in {
            idx["name"] for idx in inspector.get_indexes("documents")
        }
        assert "ix_change_items_compare_run_review_status" in {
            idx["name"] for idx in inspector.get_indexes("change_items")
        }
        assert "ix_user_notifications_user_read_created" in {
            idx["name"] for idx in inspector.get_indexes("user_notifications")
        }
        assert "ix_activity_logs_project_created" in {
            idx["name"] for idx in inspector.get_indexes("activity_logs")
        }
        assert "ix_test_cases_project_status" in {
            idx["name"] for idx in inspector.get_indexes("test_cases")
        }

        command.downgrade(alembic_config, "n8o9p0q1r2s3")
        inspector = inspect(engine)
        assert "ix_documents_project_id_document_type" not in {
            idx["name"] for idx in inspector.get_indexes("documents")
        }
        assert "ix_change_items_compare_run_review_status" not in {
            idx["name"] for idx in inspector.get_indexes("change_items")
        }

        command.upgrade(alembic_config, "head")
        engine.dispose()

        pg_up_sql = StringIO()
        pg_up_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_up_cfg.output_buffer = pg_up_sql
        settings.database_url = "postgresql+psycopg://redline:secret@127.0.0.1:5432/redline"
        command.upgrade(pg_up_cfg, "n8o9p0q1r2s3:o9p0q1r2s3t4", sql=True)
        up_sql = pg_up_sql.getvalue()
        assert "TIMESTAMP WITH TIME ZONE" in up_sql
        assert "AT TIME ZONE 'UTC'" in up_sql
        assert "ix_documents_project_id_document_type" in up_sql
        assert "ix_change_items_compare_run_review_status" in up_sql
        assert "ix_user_notifications_user_read_created" in up_sql

        pg_down_sql = StringIO()
        pg_down_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_down_cfg.output_buffer = pg_down_sql
        command.downgrade(pg_down_cfg, "o9p0q1r2s3t4:n8o9p0q1r2s3", sql=True)
        down_sql = pg_down_sql.getvalue()
        assert "TIMESTAMP WITHOUT TIME ZONE" in down_sql
        assert "DROP INDEX" in down_sql
    finally:
        settings.database_url = original_database_url


def test_ai_task_jobs_migration_sqlite_and_offline_postgres(tmp_path: Path):
    database_file = tmp_path / "alembic-ai-task-jobs.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        settings.database_url = database_url
        command.upgrade(alembic_config, "o9p0q1r2s3t4")
        engine = create_engine(database_url, connect_args={"check_same_thread": False})
        assert "ai_task_jobs" not in set(inspect(engine).get_table_names())

        command.upgrade(alembic_config, "p0q1r2s3t4u5")
        inspector = inspect(engine)
        assert "ai_task_jobs" in set(inspector.get_table_names())
        index_names = {idx["name"] for idx in inspector.get_indexes("ai_task_jobs")}
        assert {
            "ix_ai_task_jobs_status_created",
            "ix_ai_task_jobs_project_status",
            "ix_ai_task_jobs_target_active",
        } <= index_names

        command.downgrade(alembic_config, "o9p0q1r2s3t4")
        assert "ai_task_jobs" not in set(inspect(engine).get_table_names())

        command.upgrade(alembic_config, "head")
        engine.dispose()

        pg_sql = StringIO()
        pg_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_cfg.output_buffer = pg_sql
        settings.database_url = "postgresql+psycopg://redline:secret@127.0.0.1:5432/redline"
        command.upgrade(pg_cfg, "o9p0q1r2s3t4:p0q1r2s3t4u5", sql=True)
        upgrade_sql = pg_sql.getvalue()
        assert "CREATE TABLE ai_task_jobs" in upgrade_sql
        assert "TIMESTAMP WITH TIME ZONE" in upgrade_sql
        assert "ix_ai_task_jobs_target_active" in upgrade_sql
    finally:
        settings.database_url = original_database_url


def test_aligned_feed_and_candidate_indexes_migration_sqlite_and_offline_postgres(tmp_path: Path):
    database_file = tmp_path / "alembic-aligned-indexes.db"
    database_url = f"sqlite:///{database_file.as_posix()}"
    alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
    original_database_url = settings.database_url

    try:
        settings.database_url = database_url
        command.upgrade(alembic_config, "p0q1r2s3t4u5")
        engine = create_engine(database_url, connect_args={"check_same_thread": False})
        inspector = inspect(engine)
        assert "ix_user_notifications_user_id_id" not in {
            idx["name"] for idx in inspector.get_indexes("user_notifications")
        }

        command.upgrade(alembic_config, "q1r2s3t4u5v6")
        inspector = inspect(engine)
        assert {
            "ix_user_notifications_user_id_id",
            "ix_user_notifications_user_read_id",
        } <= {idx["name"] for idx in inspector.get_indexes("user_notifications")}
        assert "ix_ai_req_candidates_version_parse_id" in {
            idx["name"] for idx in inspector.get_indexes("ai_requirement_candidates")
        }
        assert "ix_activity_logs_project_created_id" in {
            idx["name"] for idx in inspector.get_indexes("activity_logs")
        }

        command.downgrade(alembic_config, "p0q1r2s3t4u5")
        inspector = inspect(engine)
        assert "ix_user_notifications_user_id_id" not in {
            idx["name"] for idx in inspector.get_indexes("user_notifications")
        }
        assert "ix_ai_req_candidates_version_parse_id" not in {
            idx["name"] for idx in inspector.get_indexes("ai_requirement_candidates")
        }
        assert "ix_activity_logs_project_created_id" not in {
            idx["name"] for idx in inspector.get_indexes("activity_logs")
        }

        command.upgrade(alembic_config, "head")
        engine.dispose()

        pg_up_sql = StringIO()
        pg_up_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_up_cfg.output_buffer = pg_up_sql
        settings.database_url = "postgresql+psycopg://redline:secret@127.0.0.1:5432/redline"
        command.upgrade(pg_up_cfg, "p0q1r2s3t4u5:q1r2s3t4u5v6", sql=True)
        up_sql = pg_up_sql.getvalue()
        assert "ix_user_notifications_user_id_id" in up_sql
        assert "ix_user_notifications_user_read_id" in up_sql
        assert "ix_ai_req_candidates_version_parse_id" in up_sql
        assert "ix_activity_logs_project_created_id" in up_sql

        pg_down_sql = StringIO()
        pg_down_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        pg_down_cfg.output_buffer = pg_down_sql
        command.downgrade(pg_down_cfg, "q1r2s3t4u5v6:p0q1r2s3t4u5", sql=True)
        down_sql = pg_down_sql.getvalue()
        assert "DROP INDEX" in down_sql
        assert "ix_user_notifications_user_id_id" in down_sql
    finally:
        settings.database_url = original_database_url



