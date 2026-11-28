"""SQLite connect pragmas and idempotent additive columns.

Uses the SQLAlchemy engine URL (``config.database.url``), not a hardcoded
relative ``streamtv.db`` scan.
"""

from __future__ import annotations

import logging
from typing import Iterable

from sqlalchemy import event, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

SQLITE_BUSY_TIMEOUT_MS = 60_000

_PRAGMA_ENGINES: set[int] = set()


def install_sqlite_pragmas(engine: Engine) -> None:
    """Enable WAL and a 60s busy timeout on each SQLite connection."""
    if engine.dialect.name != "sqlite":
        return
    if id(engine) in _PRAGMA_ENGINES:
        return
    _PRAGMA_ENGINES.add(id(engine))

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
        finally:
            cursor.close()


def _column_names(connection, table: str) -> set[str]:
    rows = connection.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return {str(row[1]) for row in rows}


def _table_names(connection) -> set[str]:
    rows = connection.execute(
        text("SELECT name FROM sqlite_master WHERE type='table'")
    ).fetchall()
    return {str(row[0]) for row in rows}


def ensure_additive_columns(engine: Engine) -> None:
    """Add columns that predate ``create_all`` on existing SQLite files."""
    if engine.dialect.name != "sqlite":
        return
    statements: list[tuple[str, str, str]] = [
        ("channels", "epg_sync_class", "ALTER TABLE channels ADD COLUMN epg_sync_class TEXT"),
        ("cached_media", "failure_class", "ALTER TABLE cached_media ADD COLUMN failure_class TEXT"),
        (
            "cached_media",
            "retry_after",
            "ALTER TABLE cached_media ADD COLUMN retry_after DATETIME",
        ),
    ]
    with engine.begin() as connection:
        tables = _table_names(connection)
        for table, column, sql in statements:
            if table not in tables:
                continue
            if column in _column_names(connection, table):
                continue
            logger.info("Adding %s.%s", table, column)
            connection.execute(text(sql))


def sqlite_file_candidates(extra: Iterable[str] | None = None) -> list[str]:
    """CLI migrators: configured URL first, then historical relative paths."""
    ordered: list[str] = []

    def _add(raw: str | None) -> None:
        if not raw or raw == ":memory:":
            return
        if raw not in ordered:
            ordered.append(raw)

    try:
        from streamtv.config import config

        url = str(config.database.url)
        if url.startswith("sqlite:///"):
            _add(url.removeprefix("sqlite:///"))
    except Exception:
        logger.debug("Could not read config.database.url for migrator paths", exc_info=True)
    for raw in extra or ():
        _add(raw)
    for raw in ("streamtv.db", "./streamtv.db", "data/streamtv.db"):
        _add(raw)
    return ordered
