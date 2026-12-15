import re
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def test_ci_workflow_runs_backend_frontend_and_pgvector_migration_smoke():
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")

    assert "pgvector/pgvector" in workflow
    assert "REDLINE_DATABASE_URL: postgresql+psycopg://redline:redline@127.0.0.1:5432/redline" in workflow
    assert "python -m alembic upgrade head" in workflow
    assert "python -m alembic current" in workflow
    assert "python -m ruff check app tests" in workflow
    assert "python -m pytest tests -q" in workflow
    assert "npm run lint" in workflow
    assert "npm run test -- --run" in workflow
    assert "npm run build" in workflow


def test_ci_workflow_includes_blocking_postgres_backend_tests_job():
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")

    assert "Backend tests (Postgres)" in workflow
    # The Postgres job passed on CI, so it now blocks merges like the other jobs.
    after_job = workflow.split("\n  backend-postgres:\n", 1)[1]
    postgres_job = re.split(r"\n  [a-z0-9-]+:\n", after_job, maxsplit=1)[0]
    assert "continue-on-error" not in postgres_job
    assert "REDLINE_TEST_DATABASE_URL: postgresql+psycopg://redline:redline@127.0.0.1:5432/redline" in workflow


def test_conftest_postgres_opt_in_skips_sqlite_only_tests(monkeypatch):
    from types import SimpleNamespace
    import tests.conftest as test_conftest

    class DummyItem:
        def __init__(self, filename: str, originalname: str):
            self.path = Path(f"/repo/src/backend/tests/{filename}")
            self.originalname = originalname
            self.markers = []

        def add_marker(self, marker):
            self.markers.append(marker)

    items = [
        DummyItem("test_alembic_parser_migration.py", "test_alembic_head"),
        DummyItem("test_database_settings.py", "test_default_url"),
        DummyItem("test_schema_baseline.py", "test_tables"),
        DummyItem("test_rag_maintenance.py", "test_health"),
        DummyItem("test_requirements_api.py", "test_is_unique_constraint_violation_supports_postgres_and_sqlite_errors"),
        DummyItem("test_requirements_api.py", "test_requirement_crud_flow"),
        DummyItem("test_projects_api.py", "test_project_crud"),
    ]

    # Without REDLINE_TEST_DATABASE_URL -> nothing skipped
    monkeypatch.delenv("REDLINE_TEST_DATABASE_URL", raising=False)
    test_conftest.pytest_collection_modifyitems(SimpleNamespace(), items)
    assert all(not item.markers for item in items)

    # With REDLINE_TEST_DATABASE_URL -> SQLite-only modules and requirement SQLite test skipped with reasons
    monkeypatch.setenv("REDLINE_TEST_DATABASE_URL", "postgresql+psycopg://redline:redline@127.0.0.1:5432/redline")
    test_conftest.pytest_collection_modifyitems(SimpleNamespace(), items)

    for item in items[:5]:
        assert len(item.markers) == 1, f"Expected skip marker on {item.path.name}::{item.originalname}"
        assert item.markers[0].name == "skip"
        assert item.markers[0].kwargs.get("reason")

    for item in items[5:]:
        assert not item.markers, f"Did not expect skip marker on {item.path.name}::{item.originalname}"


def test_conftest_postgres_schema_helper_creates_isolated_schema_and_drops_on_cleanup(monkeypatch):
    import tests.conftest as test_conftest

    admin_sql: list[str] = []
    created_engines: list[dict[str, object]] = []
    create_all_called: list[object] = []
    disposed: list[bool] = []

    class FakeConn:
        def execution_options(self, **kwargs):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def exec_driver_sql(self, sql: str):
            admin_sql.append(sql)

    class FakeAdminEngine:
        def connect(self):
            return FakeConn()

    class FakeTestEngine:
        def dispose(self):
            disposed.append(True)

    fake_test_engine = FakeTestEngine()

    def fake_create_engine(url, **kwargs):
        created_engines.append({"url": url, "kwargs": kwargs})
        return fake_test_engine

    monkeypatch.setattr(test_conftest, "create_engine", fake_create_engine)
    monkeypatch.setattr(test_conftest, "sessionmaker", lambda **kwargs: ("sessionmaker", kwargs))
    monkeypatch.setattr(test_conftest.Base.metadata, "create_all", lambda *, bind: create_all_called.append(bind))

    session_factory, cleanup = test_conftest._create_postgres_test_session_factory(
        "postgresql+psycopg://redline:redline@127.0.0.1:5432/redline",
        FakeAdminEngine(),
    )

    assert len(admin_sql) == 1
    assert admin_sql[0].startswith('CREATE SCHEMA "test_')
    schema_name = admin_sql[0].split('"')[1]
    assert len(created_engines) == 1
    assert created_engines[0]["kwargs"]["connect_args"] == {
        "options": f"-c search_path={schema_name},public"
    }
    assert create_all_called == [fake_test_engine]
    assert session_factory[0] == "sessionmaker"

    cleanup()
    assert disposed == [True]
    assert admin_sql[-1] == f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'
