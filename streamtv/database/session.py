"""Database session management"""

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from typing import Generator

from ..config import config
from .sqlite_schema import ensure_additive_columns, install_sqlite_pragmas

Base = declarative_base()

engine = create_engine(
    config.database.url,
    connect_args={"check_same_thread": False} if "sqlite" in config.database.url else {},
    pool_size=20,
    max_overflow=30,
    pool_timeout=60,
    pool_pre_ping=True,
)
install_sqlite_pragmas(engine)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Get database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema() -> None:
    """Create tables and additive columns. Safe to call repeatedly; no subprocesses."""
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    ensure_additive_columns(engine)


def init_db() -> None:
    """Initialize database tables and optional backup hooks."""
    ensure_schema()
    try:
        from streamtv.backup.hooks import register_db_hooks

        register_db_hooks()
    except Exception:
        pass
