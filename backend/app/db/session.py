"""Database engine, session factory and FastAPI dependency.

SQLite is opened with WAL, foreign keys and a busy timeout to tolerate the low
concurrency of this demo while avoiding write-lock contention.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Optional

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings


def _build_engine(url: str) -> Engine:
    connect_args: dict = {}
    kwargs: dict = {"future": True}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(url, connect_args=connect_args, **kwargs)

    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _record):  # type: ignore[no-untyped-def]
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.close()
        # Ensure the sqlite file directory exists.
        if ":///" in url:
            db_path = url.split("///", 1)[1]
            db_dir = os.path.dirname(db_path)
            if db_dir and not os.path.exists(db_dir):
                os.makedirs(db_dir, exist_ok=True)
    return engine


engine: Engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


@contextmanager
def get_db_ctx() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a session. Commits on success."""
    with get_db_ctx() as db:
        yield db


def init_db() -> None:
    """Create all tables (used in dev / tests; migrations are authoritative)."""
    from app.db.base import Base
    from app import models  # noqa: F401  ensure models registered

    Base.metadata.create_all(bind=engine)


def reset_db_for_tests(url: Optional[str] = None) -> Engine:
    """Drop and recreate all tables against an in-memory/test engine."""
    global engine, SessionLocal
    from app.db.base import Base
    from app import models  # noqa: F401

    engine = _build_engine(url or "sqlite:///:memory:")
    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(bind=engine)
    return engine
