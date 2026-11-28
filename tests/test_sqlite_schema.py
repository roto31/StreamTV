"""SQLite WAL pragmas and additive columns stay on the bound engine."""

from __future__ import annotations

import subprocess
from pathlib import Path

from sqlalchemy import create_engine, text

from streamtv.database.sqlite_schema import (
    ensure_additive_columns,
    install_sqlite_pragmas,
)


def test_sqlite_wal_and_busy_timeout(tmp_path: Path) -> None:
    db_path = tmp_path / "schema.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    install_sqlite_pragmas(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE channels (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE cached_media (id INTEGER PRIMARY KEY)"))
    ensure_additive_columns(engine)
    with engine.connect() as conn:
        mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
        channel_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(channels)")).fetchall()
        }
        media_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(cached_media)")).fetchall()
        }
    assert str(mode).lower() == "wal"
    assert int(timeout) == 60000
    assert "epg_sync_class" in channel_cols
    assert "failure_class" in media_cols
    assert "retry_after" in media_cols
    ensure_additive_columns(engine)


def test_init_db_does_not_spawn_migration_scripts(monkeypatch) -> None:
    calls: list[list[str]] = []

    def _run(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(list(args[0]) if args else [])
        raise AssertionError("init_db must not spawn migration subprocesses")

    monkeypatch.setattr(subprocess, "run", _run)
    from streamtv.database.session import ensure_schema

    ensure_schema()
    assert calls == []
