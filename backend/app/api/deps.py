"""FastAPI dependencies and exception handling."""
from __future__ import annotations

from collections.abc import Iterator

from fastapi import Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import get_logger
from app.db.session import get_db

logger = get_logger(__name__)


def db_session() -> Iterator[Session]:
    """FastAPI dependency yielding a transactional session."""
    yield from get_db()


def idempotency_key(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str | None:
    """Extract the Idempotency-Key header (optional) for deduplicating task creation."""
    return idempotency_key


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    """Convert AppError subclasses into JSON responses with the appropriate status code."""
    return JSONResponse(status_code=exc.http_status, content=exc.to_dict())


async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Catch-all handler that logs the traceback and returns a generic 500 response."""
    from app.core.errors import ErrorCode

    logger.error(
        "unhandled request error",
        exc_info=(type(exc), exc, exc.__traceback__),
    )

    return JSONResponse(
        status_code=500,
        content={"code": ErrorCode.INTERNAL_ERROR, "message": "internal error", "details": None},
    )
