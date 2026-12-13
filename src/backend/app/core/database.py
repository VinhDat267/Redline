from pathlib import Path
import sqlite3

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings


def enable_sqlite_foreign_keys(target_engine: Engine) -> Engine:
    """Attach a connect listener enabling SQLite PRAGMA foreign_keys=ON."""
    if target_engine.dialect.name != "sqlite":
        return target_engine

    @event.listens_for(target_engine, "connect")
    def _set_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        if isinstance(dbapi_connection, sqlite3.Connection):
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    return target_engine


def _ensure_local_paths() -> None:
    database_url = make_url(settings.database_url)
    if database_url.drivername.startswith("sqlite") and database_url.database not in (None, "", ":memory:"):
        Path(database_url.database).parent.mkdir(parents=True, exist_ok=True)
    Path(settings.uploads_dir).mkdir(parents=True, exist_ok=True)


_ensure_local_paths()

connect_args = {"check_same_thread": False} if settings.is_sqlite else {}
engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    pool_pre_ping=not settings.is_sqlite,
)
if settings.is_sqlite:
    enable_sqlite_foreign_keys(engine)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
