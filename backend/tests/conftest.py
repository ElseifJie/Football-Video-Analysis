"""Pytest fixtures: isolated SQLite + FastAPI TestClient."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Ensure backend package is importable when running from repo root.
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

# Force a test environment before importing app modules.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/fva_test.db")
os.environ.setdefault("ARK_API_KEY", "test-key")
os.environ.setdefault("ARK_MODEL_ID", "doubao-seed-2-1-pro-260628")
os.environ.setdefault("TOS_ACCESS_KEY", "test-ak")
os.environ.setdefault("TOS_SECRET_KEY", "test-sk")
os.environ.setdefault("TRANSCODE_TMP_DIR", "/tmp/fva_transcode")


@pytest.fixture(scope="session")
def test_engine():
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from app.db import session as session_mod
    from app.db.base import Base
    from app import models  # noqa: F401

    # Shared in-memory DB: StaticPool keeps a single connection so tables
    # created on create_all are visible to all subsequent sessions.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    session_mod.engine = engine
    session_mod.SessionLocal.configure(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def db(test_engine):
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        # Clean all rows to keep tests isolated.
        from app.models.event_relation import EventRelation
        from app.models.detected_event import DetectedEvent
        from app.models.analysis_attempt import AnalysisAttempt
        from app.models.task_video import TaskVideo
        from app.models.analysis_task import AnalysisTask
        from app.models.match_video import MatchVideo
        from app.models.match import Match
        from app.models.prompt_template import PromptTemplate

        for model in (EventRelation, DetectedEvent, AnalysisAttempt, TaskVideo, AnalysisTask, MatchVideo, Match, PromptTemplate):
            session.query(model).delete()
        session.commit()
        session.close()


@pytest.fixture()
def client(db, monkeypatch):
    """FastAPI TestClient with the test DB session injected."""
    from fastapi.testclient import TestClient

    from app.api import deps
    from app.main import app

    def _get_db():
        from app.db.session import SessionLocal

        session = SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[deps.db_session] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def seeded_prompt(db):
    """Ensure a default prompt template exists.

    Reuses the lifespan-seeded template if present (the TestClient lifespan
    calls _seed_default_template on startup) to avoid UNIQUE name conflicts.
    """
    from sqlalchemy import select

    from app.models.prompt_template import PromptTemplate
    from app.services.ark.prompt import load_default_prompt

    import uuid

    existing = db.scalars(
        select(PromptTemplate).where(PromptTemplate.name == "默认模板").limit(1)
    ).first()
    if existing is not None:
        return existing

    tpl = PromptTemplate(
        id=uuid.uuid4().hex,
        name="默认模板",
        content=load_default_prompt(),
        version=1,
        is_default=True,
    )
    db.add(tpl)
    db.commit()
    return tpl
