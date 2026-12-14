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


_NUL = "\x00"


def _contains_nul(value) -> bool:
    if isinstance(value, str):
        return _NUL in value
    if isinstance(value, dict):
        return any(_contains_nul(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_nul(item) for item in value)
    return False


def _without_nul(value):
    """Remove NUL from strings, including strings nested in parameter lists and dicts."""
    if isinstance(value, str):
        return value.replace(_NUL, "")
    if isinstance(value, dict):
        return {key: _without_nul(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_nul(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_without_nul(item) for item in value)
    return value


@event.listens_for(Engine, "before_cursor_execute", retval=True)
def _strip_nul_from_parameters(conn, cursor, statement, parameters, context, executemany):
    """Drop NUL (0x00) characters from every bound string parameter.

    PostgreSQL text columns cannot store NUL, so one NUL in a request body, an LLM
    reply, or a filter value would fail the statement and return a 500. NUL has no
    meaning in text, and the document parsers already remove it, so it is dropped here
    for every engine. Values stored on SQLite and PostgreSQL stay the same.
    """
    if parameters is None or not _contains_nul(parameters):
        return statement, parameters
    return statement, _without_nul(parameters)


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
