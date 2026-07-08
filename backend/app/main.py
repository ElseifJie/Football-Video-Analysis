"""FastAPI application entrypoint."""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.deps import app_error_handler, unhandled_exception_handler
from app.api.router import api_router
from app.api import health as health_api
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.logging import get_logger, setup_logging

logger = get_logger(__name__)


def _seed_default_template() -> None:
    """Ensure at least one prompt template exists on first boot."""
    from sqlalchemy import select

    from app.db.session import SessionLocal
    from app.models.prompt_template import PromptTemplate
    from app.services.ark.prompt import load_default_prompt

    with SessionLocal() as db:
        existing = db.scalars(select(PromptTemplate).limit(1)).first()
        if existing is not None:
            return
        tpl = PromptTemplate(
            id=uuid.uuid4().hex,
            name="默认模板",
            content=load_default_prompt(),
            version=1,
            is_default=True,
        )
        db.add(tpl)
        db.commit()
        logger.info("seeded default prompt template")


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
    setup_logging("INFO")
    from app.db.session import init_db

    init_db()
    _seed_default_template()
    # Worker recovery runs in the worker process, not the API process.
    logger.info("backend ready", extra={"app_env": settings.app_env})
    yield


app = FastAPI(
    title="Football Video Analysis API",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def reject_oversized_uploads(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Reject oversized multipart bodies before Starlette spools them to disk."""
    if request.url.path == "/api/v1/matches/upload":
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                too_large = int(content_length) > settings.upload_max_total_size_bytes
            except ValueError:
                too_large = False
            if too_large:
                return JSONResponse(
                    status_code=413,
                    content={
                        "code": ErrorCode.UPLOAD_TOO_LARGE,
                        "message": "upload request exceeds the total size limit",
                        "details": {
                            "max_total_size_bytes": settings.upload_max_total_size_bytes,
                        },
                    },
                )
    return await call_next(request)


app.include_router(health_api.router)
app.include_router(api_router)
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "football-video-analysis", "docs": "/docs", "health": "/health/live"}
