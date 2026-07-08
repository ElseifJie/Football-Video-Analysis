"""Health check endpoints (design doc §11.4)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import db_session
from app.schemas.health import LiveResponse, ReadyResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=LiveResponse)
def live() -> LiveResponse:
    return LiveResponse(status="ok")


@router.get("/ready", response_model=ReadyResponse)
def ready(db: Session = Depends(db_session)) -> ReadyResponse:
    db_status = "ok"
    redis_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"
    try:
        import redis  # type: ignore[import-untyped]

        r = redis.Redis.from_url(_redis_url())
        r.ping()
    except Exception:
        redis_status = "error"
    status = "ok" if (db_status == "ok" and redis_status == "ok") else "degraded"
    return ReadyResponse(status=status, database=db_status, redis=redis_status)


def _redis_url() -> str:
    from app.core.config import settings

    return settings.redis_url
